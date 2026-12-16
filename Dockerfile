# syntax=docker/dockerfile:1
#
# Combined image: the Next.js frontend and the FastAPI backend in one
# container, for deployment as a SINGLE Render web service.
#
# Why one service:
#   * One paid instance instead of two.
#   * The browser talks to one origin, so CORS stops being a moving part
#     and no API hostname has to be wired between two dashboards.
#
# Topology inside the container:
#   node server.js   ->  0.0.0.0:$PORT    published; serves the UI and
#                                         proxies /api/v1 and /health
#   uvicorn          ->  127.0.0.1:8000   never published
#
# The proxy lives in frontend/next.config.ts. Both processes are supervised
# by docker-entrypoint.sh, which brings the container down if either dies.
#
# backend/Dockerfile and frontend/Dockerfile are deliberately kept: they are
# what docker-compose uses for local development, where the two run apart.

# ------------------------------------------------------- frontend builder
FROM node:24-bookworm-slim AS web-deps
WORKDIR /app
COPY frontend/package.json frontend/package-lock.json* ./
RUN npm ci

FROM node:24-bookworm-slim AS web-build
WORKDIR /app
ENV NEXT_TELEMETRY_DISABLED=1
COPY --from=web-deps /app/node_modules ./node_modules
COPY frontend/ ./
# No NEXT_PUBLIC_API_BASE_URL is baked in. The served API base comes from
# API_BASE_URL, read per request by the root layout (a server component),
# and defaults to the same-origin "/api/v1".
RUN npm run build

# -------------------------------------------------------- backend builder
FROM python:3.9-slim-bookworm AS py-build
ENV PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_NO_CACHE_DIR=1
RUN apt-get update \
 && apt-get install -y --no-install-recommends build-essential \
 && rm -rf /var/lib/apt/lists/*
WORKDIR /wheels
COPY backend/requirements.txt ./
RUN python -m venv /opt/venv \
 && /opt/venv/bin/pip install --upgrade pip setuptools wheel \
 && /opt/venv/bin/pip install -r requirements.txt

# ---------------------------------------------------------------- runtime
# Python is the base and Node is copied in, rather than the reverse: the
# backend pins Python 3.9 (see backend/Dockerfile), and bookworm ships 3.11.
# The standalone Next server needs only the `node` binary, so it relocates
# cleanly; relocating a Python installation would not.
FROM python:3.9-slim-bookworm AS runtime

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    NODE_ENV=production \
    NEXT_TELEMETRY_DISABLED=1 \
    PATH="/opt/venv/bin:$PATH" \
    PYTHONPATH=/app/backend \
    STORAGE_LOCAL_ROOT=/app/storage \
    API_INTERNAL_PORT=8000

# libGL and glib are needed by opencv-python-headless at import time; curl
# is used by the healthcheck.
RUN apt-get update \
 && apt-get install -y --no-install-recommends libgl1 libglib2.0-0 curl \
 && rm -rf /var/lib/apt/lists/*

# Both images are bookworm/glibc, so the binary is compatible. npm is not
# copied: the standalone output needs no package manager at runtime.
COPY --from=node:24-bookworm-slim /usr/local/bin/node /usr/local/bin/node

COPY --from=py-build /opt/venv /opt/venv

RUN useradd --create-home --uid 10001 appuser
WORKDIR /app

COPY --chown=appuser:appuser backend/ /app/backend/
COPY --chown=appuser:appuser migrations/ /app/migrations/

# The standalone bundle carries its own server and trimmed node_modules.
COPY --from=web-build --chown=appuser:appuser /app/.next/standalone /app/web/
COPY --from=web-build --chown=appuser:appuser /app/.next/static /app/web/.next/static
COPY --from=web-build --chown=appuser:appuser /app/public /app/web/public

COPY --chown=appuser:appuser docker-entrypoint.sh /app/docker-entrypoint.sh
RUN chmod +x /app/docker-entrypoint.sh \
 && mkdir -p /app/storage && chown -R appuser:appuser /app/storage

USER appuser

# Documents the default only. Render overrides PORT, and the entrypoint
# binds whatever it is given.
EXPOSE 10000

# Hits the UI through the published port and the API through the proxy, so
# a pass means both processes are actually serving.
HEALTHCHECK --interval=30s --timeout=5s --start-period=40s --retries=3 \
  CMD curl -fsS "http://127.0.0.1:${PORT:-10000}/health" || exit 1

CMD ["/app/docker-entrypoint.sh"]
