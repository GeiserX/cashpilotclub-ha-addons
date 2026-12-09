# Built on the Home Assistant machine from CashPilotClub's published images,
# each pinned by version and index digest (one digest serves amd64 and arm64).
# Nothing is compiled: the worker image is the base (it has nftables, iptables
# and the secret shim the worker needs), and the dashboard's files come from the
# dashboard image of the same release, which has the same Python and packages.
# A version bump changes all three CashPilotClub lines together; CI checks it.
ARG CASHPILOT_VERSION=3.6.0
ARG WORKER_IMAGE=drumsergio/cashpilot-worker:3.6.0@sha256:230b853819a52c5260f7e596ed895fc34f885ec1c0f9ea099a840cee4d965747
ARG UI_IMAGE=drumsergio/cashpilot:3.6.0@sha256:cbc3ca2fbc0213a6d69d7ea113250274041d380165921b554284282833821e28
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

# The worker image's own check asks port 8081 as one container; Supervisor's
# watchdog and the launcher watch this one.
HEALTHCHECK NONE

LABEL org.opencontainers.image.title="CashPilotClub" \
      org.opencontainers.image.description="CashPilotClub's dashboard, worker and socket proxy as a Home Assistant add-on" \
      org.opencontainers.image.source="https://github.com/GeiserX/cashpilotclub-ha-addons" \
      org.opencontainers.image.licenses="MIT AND GPL-3.0-or-later"

ENTRYPOINT []
CMD ["python", "-I", "/usr/local/lib/cashpilotclub/launcher.py"]
