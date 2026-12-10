"""The launcher's choices: options, the fleet key, who runs what with which settings."""

import json
import logging
import os
import socket
import stat
import subprocess
import tempfile
from pathlib import Path
from types import SimpleNamespace

import pytest

import launcher
import render_policy


@pytest.fixture
def etc(tmp_path, monkeypatch):
    (tmp_path / "policy.digest").write_text("bf36af85a1e0f393\n")
    (tmp_path / "helper.image").write_text("drumsergio/cashpilot-worker:3.6.0@sha256:" + "a" * 64 + "\n")
    monkeypatch.setattr(launcher, "POLICY_DIGEST", tmp_path / "policy.digest")
    monkeypatch.setattr(launcher, "HELPER_IMAGE", tmp_path / "helper.image")
    return tmp_path


class TestOptions:
    def test_defaults_without_a_file(self, tmp_path):
        assert launcher.options(tmp_path / "missing.json") == {"isolation": "auto"}

    @pytest.mark.parametrize("value", ["auto", "on", "off"])
    def test_isolation(self, tmp_path, value):
        path = tmp_path / "options.json"
        path.write_text(json.dumps({"isolation": value}))
        assert launcher.options(path)["isolation"] == value

    def test_a_bad_value_falls_back_to_auto(self, tmp_path):
        path = tmp_path / "options.json"
        path.write_text(json.dumps({"isolation": "maybe; rm -rf /"}))
        assert launcher.options(path)["isolation"] == "auto"

    def test_a_broken_file_falls_back(self, tmp_path):
        path = tmp_path / "options.json"
        path.write_text("{not json")
        assert launcher.options(path) == {"isolation": "auto"}


class TestFleetKey:
    def test_made_once_and_kept(self, tmp_path):
        path = tmp_path / "fleet_key"
        first = launcher.fleet_key(path)
        assert len(first) >= 40
        assert launcher.fleet_key(path) == first
        assert stat.S_IMODE(path.stat().st_mode) == 0o600

    def test_an_empty_file_gets_a_key(self, tmp_path):
        path = tmp_path / "fleet_key"
        path.write_text("\n")
        assert launcher.fleet_key(path).strip()


def fake_stat(uid=0, gid=991, mode=0o660):
    return SimpleNamespace(st_uid=uid, st_gid=gid, st_mode=stat.S_IFSOCK | mode)


SAFE = fake_stat()
UNSAFE = {
    "gid 1000 (the dashboard's group)": fake_stat(gid=1000),
    "gid 1001 (the worker's group)": fake_stat(gid=1001),
    "gid 0": fake_stat(gid=0),
    "mode 0666": fake_stat(mode=0o666),
    "owner 1001": fake_stat(uid=1001),
}


class TestDockerSocket:
    def test_missing_means_protection_mode(self, tmp_path):
        assert launcher.docker_socket(tmp_path / "docker.sock") is None

    def test_a_plain_file_is_not_the_socket(self, tmp_path):
        path = tmp_path / "docker.sock"
        path.write_text("")
        assert launcher.docker_socket(path) is None

    def test_a_socket_gives_its_full_stat(self):
        # A short folder: pytest's tmp_path can pass the 104-byte socket path limit on macOS.
        with tempfile.TemporaryDirectory(dir="/tmp") as folder, socket.socket(socket.AF_UNIX) as sock:
            path = Path(folder) / "s"
            sock.bind(str(path))
            st = launcher.docker_socket(path)
            assert (st.st_uid, st.st_gid, st.st_mode) == (
                os.stat(path).st_uid,
                os.stat(path).st_gid,
                os.stat(path).st_mode,
            )

    def test_the_docker_group_with_0660_is_safe(self):
        assert launcher.unsafe_socket(SAFE) is None

    @pytest.mark.parametrize("st", UNSAFE.values(), ids=UNSAFE.keys())
    def test_a_socket_another_child_could_open_is_unsafe(self, st):
        assert launcher.unsafe_socket(st)


class TestChildren:
    def test_protection_mode_runs_the_dashboard_alone(self, etc):
        kids = launcher.children({"isolation": "auto"}, "k", None, "local-cashpilotclub")
        assert [k.name for k in kids] == ["ui"]

    def test_three_users(self, etc):
        kids = {k.name: k for k in launcher.children({"isolation": "on"}, "k", 991, "local-cashpilotclub")}
        assert list(kids) == ["sockguard", "worker", "ui"]
        assert kids["sockguard"].uid == 65532 and kids["sockguard"].groups == (991, 1001)
        assert kids["worker"].uid == 1001 and kids["worker"].groups == ()
        assert kids["ui"].uid == 1000 and kids["ui"].groups == ()
        assert len({k.uid for k in kids.values()}) == 3

    def test_only_the_proxy_names_the_raw_socket(self, etc):
        for kid in launcher.children({"isolation": "auto"}, "k", 991, "h"):
            blob = json.dumps(kid.env) + " ".join(kid.argv)
            assert "/run/docker.sock" not in blob.replace("/run/cashpilot-docker/docker.sock", ""), kid.name

    def test_worker_settings(self, etc):
        kids = launcher.children({"isolation": "on"}, "key", 991, "local-cashpilotclub")
        env = {k.name: k for k in kids}["worker"].env
        assert env["DOCKER_HOST"] == "unix:///run/cashpilot-docker/docker.sock"
        assert env["CASHPILOT_DATA_DIR"] == "/data/worker"
        assert env["CASHPILOT_UI_URL"] == "http://127.0.0.1:8080"
        assert env["CASHPILOT_WORKER_URL"] == "http://local-cashpilotclub:8081"
        assert env["CASHPILOT_ISOLATION"] == "on"
        assert env["CASHPILOT_UPGRADE_MODE"] == "announce"
        assert env["CASHPILOT_PROXY_POLICY"] == "bf36af85a1e0f393"
        assert env["CASHPILOT_HELPER_IMAGE"].startswith("drumsergio/cashpilot-worker:3.6.0@sha256:")
        assert env["CASHPILOT_API_KEY"] == "key"

    def test_dashboard_settings(self, etc):
        ui = launcher.children({"isolation": "auto"}, "key", 991, "h")[-1]
        env = ui.env
        assert env["CASHPILOT_DATA_DIR"] == "/data/ui"
        assert env["CASHPILOT_BASE_PATH_PROXIES"] == "172.30.32.2"
        assert env["CASHPILOT_FLEET_PORT"] == "off"
        # Trusting X-Forwarded-For from any peer would let one forge its address.
        assert "CASHPILOT_TRUSTED_PROXY" not in env
        assert "DOCKER_HOST" not in env

    def test_no_child_gets_the_supervisor_token(self, etc, monkeypatch):
        """Supervisor puts its token in the add-on's environment; no child needs it."""
        monkeypatch.setenv("SUPERVISOR_TOKEN", "secret-token")
        monkeypatch.setenv("HASSIO_TOKEN", "secret-token")
        for kid in launcher.children({"isolation": "on"}, "k", 991, "h"):
            assert "secret-token" not in json.dumps(kid.env), kid.name

    def test_every_child_has_its_own_tmp(self, etc):
        for kid in launcher.children({"isolation": "auto"}, "k", 991, "h"):
            assert kid.env["TMPDIR"] == f"/tmp/{kid.name}"


class TestDrop:
    def test_root_is_refused(self):
        with pytest.raises(SystemExit):
            launcher.drop_and_exec({"uid": 0, "groups": [], "argv": ["true"], "env": {}, "cwd": "/"})


POLICY = """\
listen:
  socket: /run/cashpilot-docker/docker.sock
  socket_mode: "0660"
  socket_gid: 1000
upstream:
  socket: /var/run/docker.sock
request_body:
  container_create:
    allowed_devices: [/dev/net/tun, /dev/dri/renderD128, /dev/kfd, /dev/ttyUSB0, /dev/ttyACM0]
    allowed_device_requests: [{driver: nvidia, allowed_capabilities: [[gpu]]}]
    allowed_bind_mounts: []
"""


class TestRenderPolicy:
    def test_hands_the_socket_to_the_worker_group(self):
        out = render_policy.render(POLICY)
        assert "  socket_gid: 1001\n" in out
        assert "socket_gid: 1000" not in out
        assert out.replace("1001", "1000") == POLICY.replace(
            "[/dev/net/tun, /dev/dri/renderD128, /dev/kfd, /dev/ttyUSB0, /dev/ttyACM0]", "[/dev/net/tun]"
        ).replace("[{driver: nvidia, allowed_capabilities: [[gpu]]}]", "[]")

    def test_keeps_the_radios_and_gpus_away(self):
        """/dev/ttyUSB0 or /dev/ttyACM0 is usually the Zigbee or Z-Wave radio on a Home Assistant machine."""
        out = render_policy.render(POLICY)
        assert "    allowed_devices: [/dev/net/tun]\n" in out
        assert "    allowed_device_requests: []\n" in out
        for device in ("ttyUSB", "ttyACM", "renderD", "kfd", "nvidia", "gpu"):
            assert device not in out

    @pytest.mark.parametrize(
        "change",
        [
            ("  socket_gid: 1000\n", ""),
            ("  socket: /var/run/docker.sock", "  socket: /srv/docker.sock"),
            ("allowed_bind_mounts: []", "allowed_bind_mounts: [/]"),
            ("    allowed_devices: [", "    allowed_devices:\n      ["),
            ("    allowed_device_requests: [", "    allowed_device_requests:\n      ["),
        ],
    )
    def test_refuses_a_policy_it_does_not_know(self, change):
        with pytest.raises(SystemExit):
            render_policy.render(POLICY.replace(*change))


class FakeProc:
    def __init__(self, code=None):
        self.code = code

    def poll(self):
        return self.code


@pytest.fixture
def boot(monkeypatch, etc):
    """main() with every helper that touches the system replaced. Records what it started."""
    seen = SimpleNamespace(started=[], watched=None, stopped=False, socket=SAFE, opens=True, outcome="reason")
    monkeypatch.setattr(launcher.os, "getuid", lambda: 0)
    monkeypatch.setattr(launcher, "options", lambda: {"isolation": "auto"})
    monkeypatch.setattr(launcher, "fleet_key", lambda: "k")
    monkeypatch.setattr(launcher, "docker_socket", lambda: seen.socket)
    monkeypatch.setattr(launcher, "prepare", lambda proxied: None)
    monkeypatch.setattr(launcher.signal, "signal", lambda *a: None)

    def start(child):
        seen.started.append(child.name)
        child.proc = FakeProc()

    def watch(kids, docker_gid):
        seen.watched = docker_gid
        if isinstance(seen.outcome, Exception):
            raise seen.outcome
        return seen.outcome

    def stop_all(kids):
        seen.stopped = True

    monkeypatch.setattr(launcher, "start", start)
    monkeypatch.setattr(launcher, "wait_for_socket", lambda path, proc: seen.opens)
    monkeypatch.setattr(launcher, "watch", watch)
    monkeypatch.setattr(launcher, "stop_all", stop_all)
    return seen


class TestMain:
    def test_a_safe_socket_runs_all_three(self, boot):
        assert launcher.main() == 1  # watch() returned a reason to stop
        assert boot.started == ["sockguard", "worker", "ui"]
        assert boot.watched == 991

    @pytest.mark.parametrize("st", UNSAFE.values(), ids=UNSAFE.keys())
    def test_an_unsafe_socket_runs_the_dashboard_alone(self, boot, st, caplog):
        boot.socket = st
        with caplog.at_level(logging.ERROR, "cashpilotclub"):
            launcher.main()
        assert boot.started == ["ui"]
        assert boot.watched is None
        assert any("not safe to share" in r.message for r in caplog.records if r.levelno == logging.ERROR)

    def test_no_socket_runs_the_dashboard_alone(self, boot, caplog):
        boot.socket = None
        with caplog.at_level(logging.WARNING, "cashpilotclub"):
            launcher.main()
        assert boot.started == ["ui"]
        assert launcher.PROTECTION_ON in caplog.text

    def test_a_proxy_that_never_opens_its_socket_is_a_failure(self, boot, caplog):
        boot.opens = False
        with caplog.at_level(logging.ERROR, "cashpilotclub"):
            assert launcher.main() == 1
        assert boot.started == ["sockguard"]
        assert boot.watched is None and boot.stopped
        assert any("did not open its socket" in r.message for r in caplog.records if r.levelno == logging.ERROR)

    def test_a_signal_is_a_clean_stop(self, boot):
        boot.outcome = launcher.Stop("SIGTERM")
        assert launcher.main() == 0
        assert boot.stopped


class TestRestarts:
    def test_the_delay_doubles_and_five_quick_crashes_give_up(self):
        r = launcher.Restarts()
        now, delays = 0.0, []
        for _ in range(5):
            now += 1
            delays.append(r.crashed(now))
            if delays[-1] is not None:
                now += delays[-1]
                r.started(now)
        assert delays == [2, 4, 8, 16, None]

    def test_the_delay_stops_at_60_seconds(self):
        r = launcher.Restarts()
        now, delays = 0.0, []
        for _ in range(8):  # one crash every 160 s: never five within 10 minutes, never up for 5
            now += 160
            delays.append(r.crashed(now))
            r.started(now + delays[-1])
        assert delays == [2, 4, 8, 16, 32, 60, 60, 60]

    def test_five_minutes_up_starts_again_from_two_seconds(self):
        r = launcher.Restarts()
        r.crashed(10)
        r.started(12)
        r.crashed(13)
        r.started(17)
        assert r.crashed(17 + 300) == 2

    def test_crashes_older_than_ten_minutes_do_not_count(self):
        r = launcher.Restarts()
        for t in (0, 100, 200, 300):
            assert r.crashed(t) is not None
        assert r.crashed(650) is not None  # 0 has left the window
        assert r.crashed(660) is None  # 100, 200, 300, 650, 660


class Clock:
    def __init__(self, until=10_000.0):
        self.now = 0.0
        self.until = until

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds
        if self.now > self.until:
            raise launcher.Stop("test over")


@pytest.fixture
def run(monkeypatch, etc, tmp_path):
    """watch() over fake children and a fake clock. ``dies`` names children whose next start exits at once."""
    state = SimpleNamespace(events=[], dies=set(), opens=True, clock=Clock())
    monkeypatch.setattr(launcher, "PROXY_SOCKET", tmp_path / "docker.sock")
    monkeypatch.setattr(launcher, "sockguard_verify", lambda gid: True)
    monkeypatch.setattr(launcher, "worker_healthy", lambda: True)
    monkeypatch.setattr(launcher, "wait_for_socket", lambda path, proc: state.opens)

    def start(child):
        state.events.append((state.clock.now, "start " + child.name))
        child.proc = FakeProc(1 if child.name in state.dies else None)

    def stop_all(kids):
        for kid in kids:
            state.events.append((state.clock.now, "stop " + kid.name))
            kid.proc.code = -15

    monkeypatch.setattr(launcher, "start", start)
    monkeypatch.setattr(launcher, "stop_all", stop_all)

    def go(kill=()):
        kids = launcher.children({"isolation": "auto"}, "k", 991, "h")
        for kid in kids:
            kid.proc = FakeProc(1 if kid.name in kill else None)
        return launcher.watch(kids, 991, clock=state.clock, sleep=state.clock.sleep)

    state.go = go
    return state


class TestWatch:
    def test_a_crashing_worker_is_restarted_with_backoff_then_stops_the_add_on(self, run):
        run.dies = {"worker"}
        reason = run.go(kill={"worker"})
        assert reason.startswith("worker exited 5 times within 10 minutes")
        assert [e for e in run.events if e[1] == "start worker"] == [
            (2, "start worker"),
            (7, "start worker"),
            (16, "start worker"),
            (33, "start worker"),
        ]

    def test_a_dead_proxy_stops_the_worker_first_and_starts_it_after(self, run):
        run.clock.until = 30
        with pytest.raises(launcher.Stop):
            run.go(kill={"sockguard"})
        assert [e[1] for e in run.events] == ["stop worker", "start sockguard", "start worker"]
        assert run.events[1][0] == 2

    def test_a_proxy_that_does_not_come_back_stops_the_add_on(self, run):
        run.opens = False
        reason = run.go(kill={"sockguard"})
        assert "did not open its socket after a restart" in reason
        assert "start worker" not in [e[1] for e in run.events]

    def test_a_dashboard_crash_leaves_the_others_running(self, run):
        run.clock.until = 30
        with pytest.raises(launcher.Stop):
            run.go(kill={"ui"})
        assert [e[1] for e in run.events] == ["start ui"]


class VerifyProc:
    def __init__(self, returncode, out, hang=False):
        self.returncode, self.out, self.hang, self.killed = returncode, out, hang, False

    def communicate(self, data=None, timeout=None):
        if self.hang and not self.killed:
            raise subprocess.TimeoutExpired("sockguard", timeout)
        return self.out, None

    def kill(self):
        self.killed = True


class TestVerify:
    def lines(self, n):
        return "".join(f"line {i}\n" for i in range(n)).encode() + b"\xff bad byte\n"

    def test_a_failure_logs_the_last_ten_lines(self, monkeypatch, caplog):
        monkeypatch.setattr(launcher, "_spawn_spec", lambda child: (VerifyProc(2, self.lines(15)), {}))
        with caplog.at_level(logging.WARNING, "cashpilotclub"):
            assert launcher.sockguard_verify(991) is False
        text = caplog.text
        assert "exited with 2" in text and "� bad byte" in text
        assert "line 6" in text and "line 5\n" not in text

    def test_a_timeout_logs_what_it_wrote(self, monkeypatch, caplog):
        proc = VerifyProc(-9, b"upstream did not answer\n", hang=True)
        monkeypatch.setattr(launcher, "_spawn_spec", lambda child: (proc, {}))
        with caplog.at_level(logging.WARNING, "cashpilotclub"):
            assert launcher.sockguard_verify(991) is False
        assert proc.killed
        assert "did not finish" in caplog.text and "upstream did not answer" in caplog.text

    def test_a_pass_logs_nothing(self, monkeypatch, caplog):
        monkeypatch.setattr(launcher, "_spawn_spec", lambda child: (VerifyProc(0, b"ok\n"), {}))
        with caplog.at_level(logging.WARNING, "cashpilotclub"):
            assert launcher.sockguard_verify(991) is True
        assert not caplog.records


class TestOwnTree:
    def test_a_restored_tree_goes_back_to_its_user(self, tmp_path, monkeypatch):
        """Supervisor restores /data as root and never chowns: every entry under a
        child's folder is handed back, and a planted link is re-owned, not followed."""
        outside = tmp_path / "outside"
        (outside / "deep").mkdir(parents=True)
        tree = tmp_path / "ui"
        (tree / "sub").mkdir(parents=True)
        (tree / "cashpilot.db").write_text("x")
        (tree / "sub" / ".fernet_key").write_text("k")
        (tree / "link").symlink_to(outside)
        calls = []
        monkeypatch.setattr(launcher.os, "lchown", lambda path, uid, gid: calls.append((path, uid, gid)))
        launcher.own_tree(tree, 1000, 1000)
        owned = {os.path.relpath(path, tree) for path, _, _ in calls}
        assert owned == {"sub", "cashpilot.db", os.path.join("sub", ".fernet_key"), "link"}
        assert {(uid, gid) for _, uid, gid in calls} == {(1000, 1000)}

    def test_prepare_re_owns_both_trees(self, tmp_path, monkeypatch):
        seen = []
        monkeypatch.setattr(launcher, "DATA", tmp_path)
        monkeypatch.setattr(launcher, "prepare_dir", lambda *a: None)
        monkeypatch.setattr(launcher, "own_tree", lambda path, uid, gid: seen.append((path, uid)))
        monkeypatch.setattr(launcher, "PROXY_SOCKET", tmp_path / "missing.sock")
        launcher.prepare(proxied=True)
        assert (tmp_path / "ui", launcher.UI_UID) in seen
        assert (tmp_path / "worker", launcher.WORKER_UID) in seen
