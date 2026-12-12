# Agent instructions: cashpilotclub-ha-addons

Home Assistant add-ons that run CashPilotClub (GeiserX/CashPilot) on Home Assistant OS.

## Layout

- `repository.yaml`: the add-on repository's name and maintainer.
- `cashpilotclub/`: the full add-on. `Dockerfile` builds on the device from CashPilotClub's worker and dashboard images and the sockguard image, each pinned by version and digest. `rootfs/usr/local/lib/cashpilotclub/` holds the launcher (`launcher.py`), the children's seccomp filter (`seccomp.py`) and the build-time policy renderer (`render_policy.py`).
- `cashpilotclub_dashboard/`: the dashboard alone, pulled as `drumsergio/cashpilot:<version>`.
- `tests/`: pytest for the launcher, the seccomp filter, the policy renderer and the pins.

## Rules

- The worker never gets the raw Docker socket. Only the sockguard user (65532) may open `/run/docker.sock`; the worker (1001) reaches Docker only through sockguard's socket; the dashboard (1000) reaches neither.
- The add-on's own container must never carry `cashpilot.deployed-by=worker`: sockguard must keep it hidden from the worker.
- Never set `CASHPILOT_TRUSTED_PROXY`. The ingress prefix is trusted only from `172.30.32.2` (`CASHPILOT_BASE_PATH_PROXIES`).
- Images are pinned by version and digest, never a floating `latest` tag. A CashPilotClub bump changes `CASHPILOT_VERSION`, `WORKER_IMAGE`, `UI_IMAGE` and the dashboard add-on's `version` together, and the add-ons' `version` and `CHANGELOG.md`.
- No file generated from CashPilotClub's GPL code is committed here: the sockguard policy is rendered at build time on the device.
- Least privilege in `config.yaml`: no `host_network`, `privileged`, `full_access`, `host_pid`, `devices` or Supervisor API access. `tests/test_pins.py` checks it.
- User-visible text says "CashPilotClub". Identifiers (image names, env vars, the HA domain `cashpilot`) keep their names.
- No real data anywhere: no box names, addresses, earnings or emails. Screenshots use invented data.

## Test

```bash
uv run --with pytest --with pyyaml pytest -q
uvx ruff check . && uvx ruff format --check .
```

The launcher and the seccomp filter need Linux to run for real; test them in a container or on a Home Assistant OS VM.
