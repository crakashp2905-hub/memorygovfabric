# The core has no runtime dependencies, so this image is the Python base plus a
# wheel and nothing else. Built in two stages only to keep the build backend out
# of the final layer.
FROM python:3.13-slim AS build
WORKDIR /src
COPY pyproject.toml README.md LICENSE ./
COPY src ./src
RUN pip install --no-cache-dir build && python -m build --wheel --outdir /dist

FROM python:3.13-slim
LABEL org.opencontainers.image.title="MemoryGovFabric" \
      org.opencontainers.image.description="Governed agent memory, valued by effect on outcomes." \
      org.opencontainers.image.source="https://github.com/crakashp2905-hub/memorygovfabric" \
      org.opencontainers.image.authors="C R Akash Preetham" \
      org.opencontainers.image.licenses="LicenseRef-Proprietary"

COPY --from=build /dist/*.whl /tmp/
# The production cryptography profile: AES-256-GCM from the maintained
# `cryptography` library only, and a store refuses to open without it.
RUN pip install --no-cache-dir "$(ls /tmp/*.whl)[crypto]" && rm /tmp/*.whl
ENV MEMORY_FABRIC_CRYPTO_PROFILE=production

# The store is a SQLite file and the container is disposable: keep them apart,
# or the first `docker rm` takes the event log with it. The log is the source of
# truth.
#
# Content keys get a volume of their own, so a copy of the database volume is
# not enough to read content. Mount and back up both; losing /keys makes the
# content in /data unreadable, which is what erasure relies on and also what a
# careless `docker rm` would do.
VOLUME ["/data", "/keys"]
ENV MEMORY_FABRIC_DB=/data/store.db \
    MEMORY_FABRIC_KEYS=/keys

# Not root: the process only ever needs to read its own package and write one
# directory, and a governance layer that runs as root is a poor advertisement.
RUN groupadd --gid 10001 fabric && useradd --create-home --uid 10001 --gid 10001 fabric \
    && mkdir -p /data /keys && chown 10001:10001 /data /keys && chmod 700 /keys
COPY docker-entrypoint.sh /usr/local/bin/docker-entrypoint.sh
# Numeric, not the name: Kubernetes' runAsNonRoot can only verify a numeric
# user, and refuses to start a container whose image names one (found by the
# chart's install check in CI).
USER 10001:10001

EXPOSE 8765

# Liveness only: every route needs the token, so any HTTP answer (a 401
# included) means the server is up; a refused or hung connection fails.
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD python -c "import http.client as h; c = h.HTTPConnection('127.0.0.1', 8765, timeout=4); c.request('HEAD', '/'); c.getresponse()"

# `serve` binds loopback by default and refuses to serve unauthenticated on any
# other address, which inside a container would mean nothing could reach it. So
# the published surface is explicit: bind all interfaces, keep token auth on,
# and let the operator decide what to expose the port to. The token is printed
# at startup; pass --token to supply your own. The entrypoint chooses key
# custody: external for a new store, in-database (with a warning) for an old one.
ENTRYPOINT ["/usr/local/bin/docker-entrypoint.sh"]
