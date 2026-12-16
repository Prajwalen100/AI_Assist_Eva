# syntax=docker/dockerfile:1
#
# Backend image: FastAPI + Celery share one image and differ only by command.
#
# Python 3.9 is deliberate, not incidental. Two runtime pins in
# requirements.txt (reportlab 4.1.0) are the last releases that support it, and
# the whole dependency set was installed and imported on 3.9 before being
# written down. Moving to a newer interpreter is a real upgrade with its own
# testing, not a Dockerfile edit.

# ---------------------------------------------------------------- builder
FROM python:3.9-slim-bookworm AS builder

ENV PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_NO_CACHE_DIR=1

# Build-only toolchain. None of this reaches the runtime image.
RUN apt-get update \
 && apt-get install -y --no-install-recommends build-essential \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /wheels
COPY backend/requirements.txt ./
RUN python -m venv /opt/venv \
 && /opt/venv/bin/pip install --upgrade pip setuptools wheel \
 && /opt/venv/bin/pip install -r requirements.txt

# ---------------------------------------------------------------- runtime
FROM python:3.9-slim-bookworm AS runtime

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PATH="/opt/venv/bin:$PATH"

# opencv-python-headless still needs libGL's loader and glib at import time.
RUN apt-get update \
 && apt-get install -y --no-install-recommends libgl1 libglib2.0-0 curl \
 && rm -rf /var/lib/apt/lists/*

COPY --from=builder /opt/venv /opt/venv

# Run as a non-root user: this process writes uploaded answer sheets to disk.
RUN useradd --create-home --uid 10001 appuser
WORKDIR /app

COPY --chown=appuser:appuser backend/ /app/backend/
COPY --chown=appuser:appuser migrations/ /app/migrations/

# Answer sheets land here when STORAGE_PROVIDER=local. Declared as a volume in
# compose; created here so the directory exists and is writable either way.
RUN mkdir -p /app/storage && chown -R appuser:appuser /app/storage

USER appuser
WORKDIR /app/backend
ENV PYTHONPATH=/app/backend \
    STORAGE_LOCAL_ROOT=/app/storage

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
  CMD curl -fsS "http://127.0.0.1:${PORT:-8000}/health" || exit 1

# Render injects PORT; honour it so the service is reachable wherever it runs.
# Shell form so ${PORT} expands. Falls back to 8000 for compose and local use.
CMD ["sh","-c","exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
