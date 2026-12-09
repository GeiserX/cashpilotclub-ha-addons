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

The launcher exits (and Supervisor's watchdog restarts the add-on) when a child
exits, when ``sockguard verify`` fails three times in a row, or when the
worker's health check has failed for five minutes. Standard library only.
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


@dataclass
class Child:
    name: str
    uid: int
    groups: tuple[int, ...]
    argv: list[str]
    env: dict[str, str]
    cwd: str = "/app"
    proc: subprocess.Popen | None = field(default=None, repr=False)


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


def docker_socket_gid(path: Path = RAW_SOCKET) -> int | None:
    """The group of the host's Docker socket, or None when Supervisor did not mount it."""
    try:
        st = path.stat()
    except FileNotFoundError:
        return None
    if not stat.S_ISSOCK(st.st_mode):
        return None
    return st.st_gid


def prepare_dir(path: Path, uid: int, gid: int, mode: int) -> None:
    path.mkdir(parents=True, exist_ok=True)
    os.chown(path, uid, gid)
    os.chmod(path, mode)


def prepare(proxied: bool) -> None:
    """Make each user's folders, owned by it alone."""
    prepare_dir(DATA / "ui", UI_UID, UI_UID, 0o700)
    prepare_dir(Path("/tmp/ui"), UI_UID, UI_UID, 0o700)
    if proxied:
        prepare_dir(DATA / "worker", WORKER_UID, WORKER_UID, 0o700)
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
        proc.wait()
        return False
    return proc.returncode == 0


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
    pass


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


def watch(kids: list[Child], docker_gid: int | None) -> str:
    """Block until a reason to stop; return it."""
    by_name = {c.name: c for c in kids}
    started = time.monotonic()
    last_verify = last_health = started
    last_healthy = started
    verify_fails = 0
    while True:
        for child in kids:
            code = child.proc.poll()
            if code is not None:
                return f"{child.name} exited with {code}"
        now = time.monotonic()
        if docker_gid is not None and now - last_verify >= VERIFY_EVERY:
            last_verify = now
            if sockguard_verify(docker_gid):
                verify_fails = 0
            else:
                verify_fails += 1
                log.warning("sockguard verify failed (%d/%d)", verify_fails, VERIFY_FAILS)
                if verify_fails >= VERIFY_FAILS:
                    return "the socket proxy failed its self-check three times"
        if "worker" in by_name and now - last_health >= HEALTH_EVERY:
            last_health = now
            if worker_healthy():
                last_healthy = now
            elif now - last_healthy >= HEALTH_GRACE:
                return f"the worker has failed its health check for {HEALTH_GRACE // 60} minutes"
        time.sleep(1)


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
    if os.getuid() != 0:
        log.error("the launcher must start as root (it drops each child to its own user)")
        return 1
    opts = options()
    key = fleet_key()
    docker_gid = docker_socket_gid()
    if docker_gid is None:
        log.warning(PROTECTION_ON)
    elif docker_gid == 0:
        log.error("the Docker socket belongs to group 0; refusing to give the proxy root's group")
        return 1
    prepare(proxied=docker_gid is not None)
    kids = children(opts, key, docker_gid, socket.gethostname())
    signal.signal(signal.SIGTERM, _on_signal)
    signal.signal(signal.SIGINT, _on_signal)
    try:
        for child in kids:
            start(child)
            if child.name == "sockguard" and not wait_for_socket(PROXY_SOCKET, child.proc):
                raise Stop("the socket proxy did not open its socket")
        reason = watch(kids, docker_gid)
        log.error("stopping: %s", reason)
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
