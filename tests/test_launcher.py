"""The launcher's choices: options, the fleet key, who runs what with which settings."""

import json
import os
import socket
import stat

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


class TestDockerSocket:
    def test_missing_means_protection_mode(self, tmp_path):
        assert launcher.docker_socket_gid(tmp_path / "docker.sock") is None

    def test_a_plain_file_is_not_the_socket(self, tmp_path):
        path = tmp_path / "docker.sock"
        path.write_text("")
        assert launcher.docker_socket_gid(path) is None

    def test_a_socket_gives_its_group(self, tmp_path):
        path = tmp_path / "s"
        with socket.socket(socket.AF_UNIX) as sock:
            sock.bind(str(path))
            assert launcher.docker_socket_gid(path) == os.stat(path).st_gid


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
    allowed_bind_mounts: []
"""


class TestRenderPolicy:
    def test_hands_the_socket_to_the_worker_group(self):
        out = render_policy.render(POLICY)
        assert "  socket_gid: 1001\n" in out
        assert "socket_gid: 1000" not in out
        assert out.replace("1001", "1000") == POLICY

    @pytest.mark.parametrize(
        "change",
        [
            ("  socket_gid: 1000\n", ""),
            ("  socket: /var/run/docker.sock", "  socket: /srv/docker.sock"),
            ("allowed_bind_mounts: []", "allowed_bind_mounts: [/]"),
        ],
    )
    def test_refuses_a_policy_it_does_not_know(self, change):
        with pytest.raises(SystemExit):
            render_policy.render(POLICY.replace(*change))
