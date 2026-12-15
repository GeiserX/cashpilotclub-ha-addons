"""The add-ons' pins and settings agree with each other and with the platform's rules."""

import re
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
DOCKERFILE = (ROOT / "cashpilotclub" / "Dockerfile").read_text()
FULL = yaml.safe_load((ROOT / "cashpilotclub" / "config.yaml").read_text())
DASHBOARD = yaml.safe_load((ROOT / "cashpilotclub_dashboard" / "config.yaml").read_text())
DIGEST = r"@sha256:[0-9a-f]{64}"


def arg(name: str) -> str:
    match = re.search(rf"^ARG {name}=(\S+)$", DOCKERFILE, re.M)
    assert match, name
    return match.group(1)


def test_every_base_is_pinned_by_version_and_digest():
    for name in ("WORKER_IMAGE", "UI_IMAGE", "SOCKGUARD_IMAGE"):
        assert re.fullmatch(rf"[a-z0-9./-]+:\d+\.\d+\.\d+{DIGEST}", arg(name)), name


def test_one_cashpilotclub_release():
    version = arg("CASHPILOT_VERSION")
    assert arg("WORKER_IMAGE").startswith(f"drumsergio/cashpilot-worker:{version}@")
    assert arg("UI_IMAGE").startswith(f"drumsergio/cashpilot:{version}@")
    # The dashboard-only add-on pulls the same release.
    assert DASHBOARD["version"] == version


def test_the_release_serves_ingress_and_survives_a_restore():
    """3.6.0 cannot run these add-ons as their docs say: it has no ingress prefix
    (GeiserX/CashPilot#1214), its worker cannot find the LAN fence's image behind
    the proxy (#1215), and its entrypoint leaves restored files to root (#1262).
    Pin the first release that has all three."""
    version = tuple(int(part) for part in arg("CASHPILOT_VERSION").split("."))
    assert version > (3, 6, 0), "pin a CashPilot release with GeiserX/CashPilot#1214, #1215 and #1262"


def test_no_floating_tag_anywhere():
    for path in ROOT.rglob("*"):
        if path.is_file() and path.suffix in ("", ".yaml", ".yml", ".md") and ".git" not in path.parts:
            assert ":latest" not in path.read_text(errors="ignore"), path


@pytest.mark.parametrize("config", [FULL, DASHBOARD], ids=["full", "dashboard"])
def test_least_privilege(config):
    for key in ("host_network", "privileged", "full_access", "host_pid", "host_ipc", "devices", "apparmor"):
        assert key not in config, key
    for key in ("hassio_api", "homeassistant_api", "auth_api", "host_dbus", "uart", "usb", "gpio", "kernel_modules"):
        assert not config.get(key), key
    assert config["arch"] == ["aarch64", "amd64"]
    assert config["ingress"] is True and config["ingress_port"] == 8080
    assert config["ports"] == {"8080/tcp": None}
    # Supervisor's watchdog follows the image's HEALTHCHECK; the watchdog key is obsolete.
    assert "watchdog" not in config
    assert config["backup"] == "cold"


def test_only_the_full_add_on_asks_for_docker():
    assert FULL["docker_api"] is True
    assert "docker_api" not in DASHBOARD


def test_the_full_add_on_is_built_here_and_the_dashboard_is_pulled():
    assert "image" not in FULL
    assert DASHBOARD["image"] == "drumsergio/cashpilot"


def test_the_ingress_proxy_is_the_only_trusted_prefix_source():
    assert DASHBOARD["environment"]["CASHPILOT_BASE_PATH_PROXIES"] == "172.30.32.2"
    assert "CASHPILOT_TRUSTED_PROXY" not in DASHBOARD["environment"]


def test_options_match_their_schema():
    assert FULL["options"] == {"isolation": "auto"}
    assert FULL["schema"] == {"isolation": "list(auto|on|off)"}


@pytest.mark.parametrize("folder", ["cashpilotclub", "cashpilotclub_dashboard"])
def test_each_add_on_has_its_documentation(folder):
    for name in ("DOCS.md", "README.md", "CHANGELOG.md"):
        assert (ROOT / folder / name).read_text().strip(), name


def test_the_full_add_on_explains_protection_mode():
    assert "Protection mode" in (ROOT / "cashpilotclub" / "DOCS.md").read_text()


@pytest.mark.parametrize("page", ["README.md", "cashpilotclub/DOCS.md", "cashpilotclub_dashboard/DOCS.md"])
def test_the_first_step_opens_the_web_ui(page):
    # Home Assistant adds no sidebar entry until Show in sidebar is turned on,
    # so every first step starts from Open Web UI and names that toggle.
    text = (ROOT / page).read_text()
    assert "**Open Web UI**" in text and "**Show in sidebar**" in text


def test_the_uninstall_removes_what_the_worker_leaves():
    # An uninstall leaves the earners, their data, the fenced network and a
    # firewall table; Home Assistant OS has no Docker shell to remove them.
    docs = (ROOT / "cashpilotclub" / "DOCS.md").read_text()
    uninstall = docs.split("## Uninstall", 1)[1].split("\n## ", 1)[0]
    for step in ("delete the service's", "ha supervisor repair", "fenced network", "ha host reboot"):
        assert step in uninstall, step


@pytest.mark.parametrize(("folder", "config"), [("cashpilotclub", FULL), ("cashpilotclub_dashboard", DASHBOARD)])
def test_the_changelog_names_the_version(folder, config):
    assert f"## {config['version']}\n" in (ROOT / folder / "CHANGELOG.md").read_text()


def test_the_image_has_a_real_healthcheck_on_the_dashboard():
    # Supervisor waits for "healthy" when the image has any healthcheck, and
    # HEALTHCHECK NONE still counts as one: the add-on would stay in "startup".
    assert not re.search(r"^HEALTHCHECK NONE", DOCKERFILE, re.M)
    check = re.search(r"^HEALTHCHECK .*\n.*$", DOCKERFILE, re.M)
    assert check and "8080" in check.group(0) and "/api/health" in check.group(0)
