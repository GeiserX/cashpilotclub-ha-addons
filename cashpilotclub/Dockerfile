# Built on the Home Assistant machine from CashPilotClub's published images,
# each pinned by version and index digest (one digest serves amd64 and arm64).
# Nothing is compiled: the worker image is the base (it has nftables, iptables
# and the secret shim the worker needs), and the dashboard's files come from the
# dashboard image of the same release, which has the same Python and packages.
# A version bump changes all three CashPilotClub lines together; CI checks it.
ARG CASHPILOT_VERSION=3.7.0
ARG WORKER_IMAGE=drumsergio/cashpilot-worker:3.7.0@sha256:19a4f7df51e4f6ae5acb0a9c5156a7ee0a8c6c607312d03b4d7e5318f907719d
ARG UI_IMAGE=drumsergio/cashpilot:3.7.0@sha256:dfeaed58129aef9f7fe9df123348ba4e92ec27364d2a824d914f4a1dc5133355
ARG SOCKGUARD_IMAGE=codeswhat/sockguard:3.0.0@sha256:5c30287664fe38b127bf244bee21fe86dc70d8f4beb7c21690627daef3b5ed7a

FROM ${UI_IMAGE} AS ui
FROM ${SOCKGUARD_IMAGE} AS sockguard

# hadolint ignore=DL3006
FROM ${WORKER_IMAGE}
ARG CASHPILOT_VERSION
ARG WORKER_IMAGE

COPY --from=ui /app/app /app/app
COPY --from=ui /app/services /app/services
COPY --from=ui /app/scripts /app/scripts
COPY --from=sockguard /sockguard /usr/local/bin/sockguard
COPY rootfs/ /

# The worker runs as 1001 (the dashboard keeps the image's user 1000), and the
# socket proxy as 65532, the user its own image runs as.
# The policy is rendered from the release in this image; the helper image is
# the one the worker starts the LAN fence and its probes from.
RUN adduser -D -H -h /data/worker -u 1001 cashpilot-worker \
    && adduser -D -H -h /tmp/sockguard -u 65532 sockguard \
    && python -I /usr/local/lib/cashpilotclub/render_policy.py /etc/cashpilotclub \
    && echo "${WORKER_IMAGE}" > /etc/cashpilotclub/helper.image \
    && chmod 0644 /etc/cashpilotclub/* \
    && /usr/local/bin/sockguard validate --config /etc/cashpilotclub/sockguard.yaml

ENV CASHPILOT_VERSION=${CASHPILOT_VERSION}

# Supervisor keeps an add-on whose image has a healthcheck in "startup" until
# the check passes (and treats HEALTHCHECK NONE as one that never does). This
# asks the dashboard, which runs in both modes; the worker image's own check
# asked port 8081, which is closed while Protection mode is on.
# http.client, not urllib: urllib would honour a proxy setting for loopback.
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
    CMD ["python", "-c", "import sys,http.client\ntry:\n    c = http.client.HTTPConnection('127.0.0.1', 8080, timeout=3)\n    c.request('GET', '/api/health')\n    sys.exit(0 if c.getresponse().status == 200 else 1)\nexcept Exception:\n    sys.exit(1)"]

LABEL org.opencontainers.image.title="CashPilotClub" \
      org.opencontainers.image.description="CashPilotClub's dashboard, worker and socket proxy as a Home Assistant add-on" \
      org.opencontainers.image.source="https://github.com/GeiserX/cashpilotclub-ha-addons" \
      org.opencontainers.image.licenses="MIT AND GPL-3.0-or-later"

ENTRYPOINT []
CMD ["python", "-I", "/usr/local/lib/cashpilotclub/launcher.py"]
