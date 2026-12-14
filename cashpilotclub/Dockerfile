# Built on the Home Assistant machine from CashPilotClub's published 4.0 Rust
# images, each pinned by version and index digest (one digest serves amd64 and
# arm64). The worker image is the base (it has nftables, iptables and the secret
# shim); the dashboard binary comes from the dashboard image, and a minimal
# python3 layer runs the launcher (D9).
# A version bump changes all three CashPilotClub lines together; CI checks it.
ARG CASHPILOT_VERSION=3.7.0
ARG WORKER_IMAGE=drumsergio/cashpilot-worker:3.7.0@sha256:19a4f7df51e4f6ae5acb0a9c5156a7ee0a8c6c607312d03b4d7e5318f907719d
ARG UI_IMAGE=drumsergio/cashpilot:3.7.0@sha256:dfeaed58129aef9f7fe9df123348ba4e92ec27364d2a824d914f4a1dc5133355
ARG SOCKGUARD_IMAGE=codeswhat/sockguard:3.0.0@sha256:5c30287664fe38b127bf244bee21fe86dc70d8f4beb7c21690627daef3b5ed7a

FROM ${UI_IMAGE} AS ui
FROM ${SOCKGUARD_IMAGE} AS sockguard

# hadolint ignore=DL3006
FROM ${WORKER_IMAGE}
ARG WORKER_IMAGE

# Minimal python3 runtime for the HA launcher (D9; rewritten in Rust in F2).
# hadolint ignore=DL3008
RUN apt-get update \
    && apt-get install -y --no-install-recommends python3 \
    && rm -rf /var/lib/apt/lists/*

COPY --from=ui /app/cashpilot-server /app/cashpilot-server
COPY --from=sockguard /sockguard /usr/local/bin/sockguard
COPY rootfs/ /

# The worker runs as 1001 (the dashboard keeps uid 1000), and the socket proxy
# as 65532. The narrowed HA policy (worker GID 1001, /dev/net/tun only, no GPU
# device requests) is rendered directly by cashpilot-worker policy render.
RUN useradd -M -d /data/worker -u 1001 cashpilot-worker \
    && useradd -M -d /tmp/sockguard -u 65532 sockguard \
    && /app/cashpilot-worker policy render --profile ha --out /etc/cashpilotclub \
    && echo "${WORKER_IMAGE}" > /etc/cashpilotclub/helper.image \
    && chmod 0644 /etc/cashpilotclub/* \
    && /usr/local/bin/sockguard validate --config /etc/cashpilotclub/sockguard.yaml

# Supervisor keeps an add-on whose image has a healthcheck in "startup" until
# the check passes (and treats HEALTHCHECK NONE as one that never does).
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
    CMD ["python3", "-c", "import sys,http.client\ntry:\n    c = http.client.HTTPConnection('127.0.0.1', 8080, timeout=3)\n    c.request('GET', '/api/health')\n    sys.exit(0 if c.getresponse().status == 200 else 1)\nexcept Exception:\n    sys.exit(1)"]

LABEL org.opencontainers.image.title="CashPilotClub" \
      org.opencontainers.image.description="CashPilotClub's dashboard, worker and socket proxy as a Home Assistant add-on" \
      org.opencontainers.image.source="https://github.com/GeiserX/cashpilotclub-ha-addons" \
      org.opencontainers.image.licenses="MIT AND GPL-3.0-or-later"

ENTRYPOINT []
CMD ["python3", "-I", "/usr/local/lib/cashpilotclub/launcher.py"]
