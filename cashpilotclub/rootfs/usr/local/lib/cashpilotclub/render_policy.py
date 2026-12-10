"""Write the socket proxy's policy for this add-on, from the CashPilotClub release in the image.

Runs once, at image build, inside the image (``/app`` holds the release). The
policy is the one the release ships for its compose install
(``app.socket_policy.policy()``), changed in one place: the proxy hands its
socket to the worker's group, 1001 here (the compose install's worker is 1000,
which is the dashboard's user in this add-on). It also writes the release's
own fingerprint of the policy, which the worker compares to know its proxy
runs the policy it was built for.

It also narrows the devices a created container may ask for to /dev/net/tun
(Mysterium), and allows no GPU device requests. The release also allows USB
serial ports (for a GNSS receiver), GPU render nodes and NVIDIA GPUs. On a Home
Assistant machine /dev/ttyUSB0 or /dev/ttyACM0 is usually the Zigbee or Z-Wave
radio, so a worker that was taken over must not be able to hand it to a
container.

Nothing generated from the release is kept in this repository: the policy is
made on the device, from the image pinned by digest in the Dockerfile.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

GID_LINE = re.compile(r"^(  socket_gid: )1000$", re.M)
DEVICES_LINE = re.compile(r"^(    allowed_devices: )\[[^\]\n]*\]$", re.M)
DEVICES = "/dev/net/tun"
REQUESTS_LINE = re.compile(r"^(    allowed_device_requests: )\[[^\n]*\]$", re.M)
UPSTREAM_LINE = re.compile(r"^upstream:\n  socket: /var/run/docker\.sock$", re.M)
WORKER_GID = 1001


def render(policy: str) -> str:
    """The compose policy with the add-on's worker group. Refuses a policy it does not recognise."""
    if len(GID_LINE.findall(policy)) != 1:
        raise SystemExit("the release's policy no longer has exactly one `socket_gid: 1000` line; review it")
    if not UPSTREAM_LINE.search(policy):
        raise SystemExit("the release's policy no longer reads the Docker socket at /var/run/docker.sock")
    if "allowed_bind_mounts: []" not in policy:
        raise SystemExit("the release's policy allows bind mounts by default; review it")
    if len(DEVICES_LINE.findall(policy)) != 1:
        raise SystemExit("the release's policy no longer has exactly one `allowed_devices: [...]` line; review it")
    if len(REQUESTS_LINE.findall(policy)) != 1:
        raise SystemExit("the release's policy no longer has one `allowed_device_requests: [...]` line; review it")
    policy = DEVICES_LINE.sub(rf"\g<1>[{DEVICES}]", policy)
    policy = REQUESTS_LINE.sub(r"\g<1>[]", policy)
    return GID_LINE.sub(rf"\g<1>{WORKER_GID}", policy)


def main(out_dir: str = "/etc/cashpilotclub") -> int:
    sys.path.insert(0, "/app")
    from app import socket_policy  # the release's own module

    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    (out / "sockguard.yaml").write_text(render(socket_policy.policy()))
    (out / "policy.digest").write_text(socket_policy.digest() + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))
