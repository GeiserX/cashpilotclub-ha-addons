"""Start CashPilotClub's socket proxy, worker and dashboard in one add-on container, as three users.

Supervisor gives this add-on the host's Docker socket (``docker_api``) as root.
CashPilotClub's own rule is that the worker never holds that socket: in the
compose install a socket proxy (sockguard) holds it and the worker reaches
Docker only through the proxy's filtered socket. Here the three run in one
container, so the launcher keeps them apart by user instead:

=========  ===========  =====================================  =========================
process    uid:gid      extra groups                           can open
=========  ===========  =====================================  =========================
sockguard  65532:65532  the docker socket's group, 1001         /run/docker.sock
worker     1001:1001    -                                      the proxy's socket only
dashboard  1000:1000    -                                      neither socket
=========  ===========  =====================================  =========================

Each child empties its capability bounding set, sets no_new_privs and loads
the seccomp filter in ``seccomp.py`` before ``exec``, so none can get root back.

The launcher shares the socket only when that is safe. When Supervisor did not
mount it (Protection mode on), or when its owner, group or mode would let the
worker or the dashboard open it directly, the dashboard runs alone. The launcher
never changes the host's socket.

The launcher restarts a child that exits. The delay starts at 2 seconds and
doubles up to 60; it goes back to 2 seconds once the child has run for 5
minutes. When the socket proxy exits, the launcher stops the worker first,
starts the proxy again, waits for its socket, and then starts the worker.

The launcher exits with code 1 (so Supervisor's watchdog, when the user turned
it on, restarts the add-on) when one child exits five times within 10 minutes,
when the proxy does not open its socket, when ``sockguard verify`` fails three
times in a row, or when the worker's health check has failed for five minutes.
It exits with code 0 only on SIGTERM or SIGINT. Standard library only.
"""

from __future__ import annotations

import ctypes
import http.client
import json
import logging
import os
import secrets
import signal
import socket
import stat
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

log = logging.getLogger("cashpilotclub")

DATA = Path(os.getenv("CASHPILOTCLUB_DATA", "/data"))
OPTIONS = DATA / "options.json"
FLEET_KEY = DATA / "fleet_key"
RAW_SOCKET = Path(os.getenv("CASHPILOTCLUB_RAW_SOCKET", "/run/docker.sock"))
PROXY_DIR = Path("/run/cashpilot-docker")
PROXY_SOCKET = PROXY_DIR / "docker.sock"
ETC = Path("/etc/cashpilotclub")
POLICY = ETC / "sockguard.yaml"
POLICY_DIGEST = ETC / "policy.digest"
HELPER_IMAGE = ETC / "helper.image"
SOCKGUARD = "/usr/local/bin/sockguard"
PYTHON = "/app/.venv/bin/python"
#: Home Assistant's ingress proxy on the hassio network. Only its prefix header is believed.
INGRESS_PROXY = "172.30.32.2"

UI_UID = 1000
WORKER_UID = 1001
SOCKGUARD_UID = 65532
#: The ids the worker and the dashboard run as; each child's gid equals its uid.
CHILD_IDS = frozenset({UI_UID, WORKER_UID})

ISOLATION = ("auto", "on", "off")
PROTECTION_ON = (
    "Protection mode is on, so this add-on cannot start earners on this machine. "
    "The dashboard runs alone. To run earners here, turn Protection mode off on the "
    "add-on's Info tab and restart the add-on (see the Documentation tab first). "
    "Workers on other machines can still pair with this dashboard."
)

VERIFY_EVERY = 60
VERIFY_FAILS = 3
HEALTH_EVERY = 30
HEALTH_GRACE = 300  # the worker may fail its health check this long before the add-on restarts
STOP_TIMEOUT = 20
VERIFY_TAIL = 10  # lines of a failed ``sockguard verify`` to log

RESTART_FIRST = 2.0
RESTART_MAX = 60.0
RESTART_STABLE = 300.0  # a child up this long starts again from the first delay
CRASH_LIMIT = 5
CRASH_WINDOW = 600.0  # this many crashes of one child within this window stop the add-on


@dataclass
class Restarts:
    """When to start a crashed child again, and when to give up. Pure: the caller passes the time."""

    first: float = RESTART_FIRST
    most: float = RESTART_MAX
    stable: float = RESTART_STABLE
    limit: int = CRASH_LIMIT
    window: float = CRASH_WINDOW
    delay: float = 0.0
    up_since: float = 0.0
    crashes: list[float] = field(default_factory=list)

    def started(self, now: float) -> None:
        self.up_since = now

    def crashed(self, now: float) -> float | None:
        """Record a crash. Return the seconds to wait before the next start, or None to give up."""
        if now - self.up_since >= self.stable:
            self.delay = 0.0
        self.crashes = [t for t in self.crashes if now - t < self.window] + [now]
        if len(self.crashes) >= self.limit:
            return None
        self.delay = self.first if not self.delay else min(self.delay * 2, self.most)
        return self.delay


@dataclass
class Child:
    name: str
    uid: int
    groups: tuple[int, ...]
    argv: list[str]
    env: dict[str, str]
    cwd: str = "/app"
    proc: subprocess.Popen | None = field(default=None, repr=False)
    restarts: Restarts = field(default_factory=Restarts, repr=False)
    #: When to start the child again after it exited; None while it runs.
    due: float | None = field(default=None, repr=False)


def options(path: Path = OPTIONS) -> dict:
    """The add-on's options, with the defaults for a missing or broken file."""
    try:
        raw = json.loads(path.read_text())
    except (OSError, ValueError):
        raw = {}
    isolation = raw.get("isolation", "auto")
    if isolation not in ISOLATION:
        log.warning("isolation %r is not one of %s; using auto", isolation, ", ".join(ISOLATION))
        isolation = "auto"
    return {"isolation": isolation}


def fleet_key(path: Path = FLEET_KEY) -> str:
    """The dashboard's enrollment key for its own worker, made once and kept in /data (root only)."""
    try:
        key = path.read_text().strip()
        if key:
            return key
    except FileNotFoundError:
        pass
    key = secrets.token_urlsafe(32)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as fh:
        fh.write(key + "\n")
    return key


def docker_socket(path: Path = RAW_SOCKET) -> os.stat_result | None:
    """The stat of the host's Docker socket, or None when Supervisor did not mount it."""
    try:
        st = path.stat()
    except FileNotFoundError:
        return None
    if not stat.S_ISSOCK(st.st_mode):
        return None
    return st


def unsafe_socket(st: os.stat_result) -> str | None:
    """Why the socket must not be shared with the proxy, or None when it is safe.

    Only the proxy may open the socket. A socket in group 0, in a group the
    worker or the dashboard runs as, owned by one of the children's users, or
    open to every user would let another child (or root's group) past the proxy.
    """
    if st.st_gid == 0:
        return "it belongs to group 0, and the proxy must not get root's group"
    if st.st_gid in CHILD_IDS:
        return f"its group {st.st_gid} is the worker's or the dashboard's own group"
    if st.st_uid in CHILD_IDS | {SOCKGUARD_UID}:
        return f"its owner {st.st_uid} is a user this add-on runs a process as"
    if st.st_mode & 0o007:
        return f"its mode {stat.S_IMODE(st.st_mode):04o} lets every user open it"
    return None


def prepare_dir(path: Path, uid: int, gid: int, mode: int) -> None:
    path.mkdir(parents=True, exist_ok=True)
    os.chown(path, uid, gid)
    os.chmod(path, mode)


def own_tree(path: Path, uid: int, gid: int) -> None:
    """Give everything under ``path`` to one user.

    Supervisor restores a backup with copytree, as root, and never chowns, so
    every restored file belongs to root and the child could not open its own
    database or keys. lchown and no followlinks: a link a child planted is
    re-owned itself and never redirects the chown to its target.
    """
    for root, dirs, files in os.walk(path, followlinks=False):
        for name in dirs + files:
            os.lchown(os.path.join(root, name), uid, gid)


def prepare(proxied: bool) -> None:
    """Make each user's folders, owned by it alone."""
    prepare_dir(DATA / "ui", UI_UID, UI_UID, 0o700)
    own_tree(DATA / "ui", UI_UID, UI_UID)
    prepare_dir(Path("/tmp/ui"), UI_UID, UI_UID, 0o700)
    if proxied:
        prepare_dir(DATA / "worker", WORKER_UID, WORKER_UID, 0o700)
        own_tree(DATA / "worker", WORKER_UID, WORKER_UID)
        prepare_dir(Path("/tmp/worker"), WORKER_UID, WORKER_UID, 0o700)
        prepare_dir(Path("/tmp/sockguard"), SOCKGUARD_UID, SOCKGUARD_UID, 0o700)
        # The proxy creates its socket here; the worker's group may enter and use it.
        prepare_dir(PROXY_DIR, SOCKGUARD_UID, WORKER_UID, 0o750)
        try:
            PROXY_SOCKET.unlink()
        except FileNotFoundError:
            pass


def _base_env(name: str, home: str) -> dict[str, str]:
    env = {
        "PATH": "/app/.venv/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin",
        "HOME": home,
        "TMPDIR": f"/tmp/{name}",
        "PYTHONUNBUFFERED": "1",
        "PYTHONDONTWRITEBYTECODE": "1",
        "LANG": "C.UTF-8",
    }
    for key in ("TZ", "CASHPILOT_VERSION"):
        if os.environ.get(key):
            env[key] = os.environ[key]
    return env


def _read(path: Path) -> str:
    return path.read_text().strip()


def children(opts: dict, key: str, docker_gid: int | None, hostname: str) -> list[Child]:
    """What to run. Without the Docker socket (Protection mode on) only the dashboard."""
    ui_env = _base_env("ui", str(DATA / "ui")) | {
        "CASHPILOT_DATA_DIR": str(DATA / "ui"),
        "CASHPILOT_FLEET_DIR": str(DATA / "ui"),
        "CASHPILOT_API_KEY": key,
        # Port 8080 serves the box routes too; a second TLS port has nothing to add here.
        "CASHPILOT_FLEET_PORT": "off",
        "CASHPILOT_BASE_PATH_PROXIES": INGRESS_PROXY,
        "CASHPILOT_UPGRADE_MODE": "announce",
    }
    ui = Child(
        "ui",
        UI_UID,
        (),
        [PYTHON, "-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8080", "--no-access-log"],
        ui_env,
    )
    if docker_gid is None:
        return [ui]
    sockguard = Child(
        "sockguard",
        SOCKGUARD_UID,
        (docker_gid, WORKER_UID),
        [SOCKGUARD, "serve", "--config", str(POLICY)],
        _base_env("sockguard", "/tmp/sockguard"),
        cwd="/",
    )
    worker_env = _base_env("worker", str(DATA / "worker")) | {
        "CASHPILOT_DATA_DIR": str(DATA / "worker"),
        "CASHPILOT_FLEET_DIR": str(DATA / "worker"),
        "DOCKER_HOST": f"unix://{PROXY_SOCKET}",
        "CASHPILOT_API_KEY": key,
        "CASHPILOT_UI_URL": "http://127.0.0.1:8080",
        # The add-on's own name on Home Assistant's network, where the dashboard reaches it.
        "CASHPILOT_WORKER_URL": f"http://{hostname}:8081",
        "CASHPILOT_WORKER_NAME": hostname,
        "CASHPILOT_ISOLATION": opts["isolation"],
        # Supervisor updates the add-on; the dashboard must not try.
        "CASHPILOT_UPGRADE_MODE": "announce",
        "CASHPILOT_PROXY_POLICY": _read(POLICY_DIGEST),
        # The worker cannot see its own container (the proxy hides it), so the
        # fence helper and the probes run from this image instead.
        "CASHPILOT_HELPER_IMAGE": _read(HELPER_IMAGE),
    }
    worker = Child(
        "worker",
        WORKER_UID,
        (),
        [PYTHON, "-m", "uvicorn", "app.worker_api:app", "--host", "0.0.0.0", "--port", "8081", "--no-access-log"],
        worker_env,
    )
    return [sockguard, worker, ui]


# --- dropping privileges ------------------------------------------------------------------------

PR_CAPBSET_DROP = 24
PR_SET_SECUREBITS = 28
PR_CAP_AMBIENT = 47
PR_CAP_AMBIENT_CLEAR_ALL = 4


def _prctl(*args: int) -> int:
    libc = ctypes.CDLL(None, use_errno=True)
    libc.prctl.argtypes = [ctypes.c_int, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_ulong]
    return libc.prctl(*(list(args) + [0] * (5 - len(args))))


def drop_and_exec(spec: dict) -> None:
    """Become ``spec``'s user with nothing to regain root with, then exec its program. Runs in the child."""
    import seccomp  # beside this file

    uid, groups, argv = spec["uid"], spec["groups"], spec["argv"]
    if uid == 0:
        raise SystemExit("refusing to run a child as root")
    _prctl(PR_CAP_AMBIENT, PR_CAP_AMBIENT_CLEAR_ALL)
    cap = 0
    while _prctl(PR_CAPBSET_DROP, cap) == 0:  # EINVAL past the last capability the kernel knows
        cap += 1
    if cap == 0:
        raise SystemExit("could not empty the capability bounding set")
    os.setgroups(list(groups))
    os.setgid(uid)
    os.setuid(uid)
    if os.getuid() != uid or os.geteuid() != uid or 0 in os.getgroups():
        raise SystemExit("could not drop to the child's user")
    try:
        os.setuid(0)
    except PermissionError:
        pass
    else:
        raise SystemExit("could get root back after dropping it")
    os.umask(0o077)
    seccomp.install()
    os.chdir(spec["cwd"])
    os.execvpe(argv[0], argv, spec["env"])


# --- watching -----------------------------------------------------------------------------------


def worker_healthy(timeout: float = 5) -> bool:
    try:
        conn = http.client.HTTPConnection("127.0.0.1", 8081, timeout=timeout)
        conn.request("GET", "/api/health")
        return conn.getresponse().status == 200
    except (OSError, http.client.HTTPException):
        return False


def sockguard_verify(docker_gid: int) -> bool:
    proc, spec = _spawn_spec(
        Child(
            "verify",
            SOCKGUARD_UID,
            (docker_gid, WORKER_UID),
            [SOCKGUARD, "verify", "--config", str(POLICY)],
            _base_env("sockguard", "/tmp/sockguard"),
            cwd="/",
        )
    )
    try:
        out, _ = proc.communicate(json.dumps(spec).encode(), timeout=30)
    except subprocess.TimeoutExpired:
        proc.kill()
        out, _ = proc.communicate()  # what it wrote before the timeout
        _log_tail("sockguard verify did not finish in 30 seconds", out)
        return False
    if proc.returncode != 0:
        _log_tail(f"sockguard verify exited with {proc.returncode}", out)
        return False
    return True


def _log_tail(reason: str, out: bytes | None) -> None:
    lines = (out or b"").decode(errors="replace").splitlines()[-VERIFY_TAIL:]
    if lines:
        log.warning("%s. Its last lines:\n%s", reason, "\n".join(lines))
    else:
        log.warning("%s with no output", reason)


def _spawn_spec(child: Child):
    spec = {"uid": child.uid, "groups": list(child.groups), "argv": child.argv, "env": child.env, "cwd": child.cwd}
    proc = subprocess.Popen(
        [sys.executable, "-I", __file__, "--exec"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE if child.name == "verify" else None,
        stderr=subprocess.STDOUT if child.name == "verify" else None,
        close_fds=True,
        env={"PATH": "/usr/sbin:/usr/bin:/sbin:/bin"},
    )
    return proc, spec


def start(child: Child) -> None:
    log.info("starting %s as uid %d", child.name, child.uid)
    proc, spec = _spawn_spec(child)
    proc.stdin.write(json.dumps(spec).encode())
    proc.stdin.close()
    child.proc = proc


def wait_for_socket(path: Path, proc: subprocess.Popen, timeout: float = 30) -> bool:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if proc.poll() is not None:
            return False
        if path.is_socket():
            return True
        time.sleep(0.2)
    return False


class Stop(Exception):
    """SIGTERM or SIGINT: a clean stop."""


class StartupError(Exception):
    """The add-on could not start. Supervisor must see a failure."""


def _on_signal(signum, _frame):
    raise Stop(signal.Signals(signum).name)


def stop_all(kids: list[Child]) -> None:
    for child in reversed(kids):
        if child.proc and child.proc.poll() is None:
            child.proc.terminate()
    end = time.monotonic() + STOP_TIMEOUT
    for child in reversed(kids):
        if child.proc:
            try:
                child.proc.wait(max(0.1, end - time.monotonic()))
            except subprocess.TimeoutExpired:
                log.warning("%s did not stop in time; killing it", child.name)
                child.proc.kill()
                child.proc.wait()


def _restart(child: Child, now: float) -> None:
    child.due = None
    start(child)
    child.restarts.started(now)


def watch(kids: list[Child], docker_gid: int | None, clock=time.monotonic, sleep=time.sleep) -> str:
    """Start again each child that exits. Block until a reason to stop the add-on, and return it."""
    by_name = {c.name: c for c in kids}
    proxy, worker = by_name.get("sockguard"), by_name.get("worker")
    now = clock()
    for child in kids:
        child.restarts.started(now)
    last_verify = last_health = last_healthy = now
    verify_fails = 0
    while True:
        now = clock()
        for child in kids:
            if child.due is not None:
                if now < child.due:
                    continue
                if child is worker and proxy is not None and proxy.due is not None:
                    continue  # the worker waits for its proxy
                if child is proxy:
                    PROXY_SOCKET.unlink(missing_ok=True)  # so the wait sees the new socket, not the old file
                _restart(child, now)
                if child is proxy and not wait_for_socket(PROXY_SOCKET, child.proc):
                    return "the socket proxy did not open its socket after a restart"
                if child is worker:
                    last_health = last_healthy = now
                continue
            code = child.proc.poll()
            if code is None:
                continue
            delay = child.restarts.crashed(now)
            if delay is None:
                return (
                    f"{child.name} exited {CRASH_LIMIT} times within {CRASH_WINDOW / 60:.0f} minutes (last code {code})"
                )
            log.error("%s exited with %d; starting it again in %.0f seconds", child.name, code, delay)
            child.due = now + delay
            if child is proxy and worker is not None and worker.due is None:
                log.warning("stopping the worker until the socket proxy is back")
                stop_all([worker])
                worker.due = now
        if proxy is not None and proxy.due is None and now - last_verify >= VERIFY_EVERY:
            last_verify = now
            if sockguard_verify(docker_gid):
                verify_fails = 0
            else:
                verify_fails += 1
                log.warning("sockguard verify failed (%d/%d)", verify_fails, VERIFY_FAILS)
                if verify_fails >= VERIFY_FAILS:
                    return "the socket proxy failed its self-check three times"
        if worker is not None and worker.due is None and now - last_health >= HEALTH_EVERY:
            last_health = now
            if worker_healthy():
                last_healthy = now
            elif now - last_healthy >= HEALTH_GRACE:
                return f"the worker has failed its health check for {HEALTH_GRACE // 60} minutes"
        sleep(1)


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
    if os.getuid() != 0:
        log.error("the launcher must start as root (it drops each child to its own user)")
        return 1
    opts = options()
    key = fleet_key()
    st = docker_socket()
    docker_gid = None
    if st is None:
        log.warning(PROTECTION_ON)
    elif why := unsafe_socket(st):
        log.error(
            "The Docker socket is not safe to share: %s. The dashboard runs alone, and the add-on did not "
            "change the socket. Workers on other machines can still pair with this dashboard.",
            why,
        )
    else:
        docker_gid = st.st_gid
    prepare(proxied=docker_gid is not None)
    kids = children(opts, key, docker_gid, socket.gethostname())
    signal.signal(signal.SIGTERM, _on_signal)
    signal.signal(signal.SIGINT, _on_signal)
    try:
        for child in kids:
            start(child)
            if child.name == "sockguard" and not wait_for_socket(PROXY_SOCKET, child.proc):
                raise StartupError("the socket proxy did not open its socket")
        reason = watch(kids, docker_gid)
        log.error("stopping: %s", reason)
        code = 1
    except StartupError as why:
        log.error("stopping: %s", why)
        code = 1
    except Stop as why:
        log.info("stopping: %s", why)
        code = 0
    finally:
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
        stop_all(kids)
    return code


if __name__ == "__main__":
    if sys.argv[1:] == ["--exec"]:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        drop_and_exec(json.loads(sys.stdin.read()))
    else:
        sys.exit(main())
