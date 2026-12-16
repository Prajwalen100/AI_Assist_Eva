# syntax=docker/dockerfile:1
#
# Frontend image: Next.js 16 App Router, built to a standalone server.
#
# NEXT_PUBLIC_API_BASE_URL is inlined into the client bundle at BUILD time, not
# read at runtime. Pointing a built image at a different API therefore means
# rebuilding it - pass --build-arg, as docker-compose.yml does. This is a
# property of Next.js, not a choice made here, and it is the reason the value
# appears as an ARG rather than only in the runtime environment.

# ------------------------------------------------------------ dependencies
FROM node:24-bookworm-slim AS deps
WORKDIR /app
COPY frontend/package.json frontend/package-lock.json* ./
RUN npm ci

# ----------------------------------------------------------------- builder
FROM node:24-bookworm-slim AS builder
WORKDIR /app

ARG NEXT_PUBLIC_API_BASE_URL=http://localhost:8000/api/v1
ENV NEXT_PUBLIC_API_BASE_URL=${NEXT_PUBLIC_API_BASE_URL} \
    NEXT_TELEMETRY_DISABLED=1

COPY --from=deps /app/node_modules ./node_modules
COPY frontend/ ./
RUN npm run build

# ----------------------------------------------------------------- runtime
FROM node:24-bookworm-slim AS runtime
WORKDIR /app

ENV NODE_ENV=production \
    NEXT_TELEMETRY_DISABLED=1 \
    PORT=3000 \
    HOSTNAME=0.0.0.0

RUN apt-get update \
 && apt-get install -y --no-install-recommends curl \
 && rm -rf /var/lib/apt/lists/* \
 && useradd --create-home --uid 10001 nextjs

# The standalone output carries its own minimal server and node_modules.
COPY --from=builder --chown=nextjs:nextjs /app/.next/standalone ./
COPY --from=builder --chown=nextjs:nextjs /app/.next/static ./.next/static
COPY --from=builder --chown=nextjs:nextjs /app/public ./public

USER nextjs
EXPOSE 3000
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
  CMD curl -fsS http://127.0.0.1:3000/login || exit 1

CMD ["node", "server.js"]
