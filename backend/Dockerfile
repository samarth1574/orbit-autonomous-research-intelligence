# syntax=docker/dockerfile:1
# -----------------------------------------------------------------------------
# ORBIT backend image: one image for the API and the worker.
#
#   docker build -t orbit-backend ./backend                      # with the local-ml extra
#   docker build --build-arg EXTRAS= -t orbit-backend ./backend  # without (no local models)
#
#   API     (default)  uvicorn --factory app.main:create_app --host 0.0.0.0 --port 8000
#   worker             python -m app.workers
#   migrate            alembic upgrade head
#
# Dependencies come only from uv.lock (`uv sync --frozen`); the runtime stage
# has no uv, no compilers and runs as an unprivileged user. Configuration and
# secrets are passed as environment variables at run time, never baked in.
# -----------------------------------------------------------------------------

ARG PYTHON_IMAGE=python:3.13.17-slim
ARG UV_IMAGE=ghcr.io/astral-sh/uv:0.13.8

FROM ${UV_IMAGE} AS uv

# --- build: resolve the locked environment into /app/.venv -------------------
FROM ${PYTHON_IMAGE} AS build
COPY --from=uv /uv /usr/local/bin/uv
# Space-separated optional extras from pyproject.toml; `local-ml` = fastembed
# (local embeddings and cross-encoder; model weights download on first use).
ARG EXTRAS="local-ml"
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/app/.venv
WORKDIR /app
RUN --mount=type=cache,target=/root/.cache/uv \
    --mount=type=bind,source=uv.lock,target=uv.lock \
    --mount=type=bind,source=pyproject.toml,target=pyproject.toml \
    set -eu; \
    extras=""; for extra in $EXTRAS; do extras="$extras --extra $extra"; done; \
    uv sync --frozen --no-dev --no-install-project $extras
COPY . .

# --- runtime -----------------------------------------------------------------
FROM ${PYTHON_IMAGE} AS runtime
LABEL org.opencontainers.image.title="orbit-backend" \
      org.opencontainers.image.description="ORBIT API and worker" \
      org.opencontainers.image.licenses="MIT"
# Tesseract (with English data) reads scanned uploads: images and image-only
# PDF pages. It runs as a subprocess with no shell, a timeout and fixed
# arguments (app/rag/ocr.py). Set OCR_ENGINE=none to disable OCR.
RUN apt-get update \
 && apt-get install -y --no-install-recommends tesseract-ocr \
 && rm -rf /var/lib/apt/lists/* \
 && groupadd --system --gid 10001 orbit \
 && useradd --system --uid 10001 --gid orbit --home-dir /app --no-create-home --shell /usr/sbin/nologin orbit \
 && mkdir -p /data \
 && chown orbit:orbit /data
WORKDIR /app
COPY --from=build --chown=root:root /app /app
# Recorded in each report's reproducibility metadata (pass the commit at build time).
ARG ORBIT_GIT_SHA=unknown
# The image is the production artifact: it fails closed (production refusals on)
# unless APP_ENV is overridden, e.g. by the local Compose stack.
ENV PATH="/app/.venv/bin:${PATH}" \
    APP_ENV=production \
    ORBIT_GIT_SHA=${ORBIT_GIT_SHA} \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    STORAGE_DIR=/data \
    PORT=8000
USER orbit:orbit
# Uploads and the local model cache live under STORAGE_DIR; the API and the
# worker must share it (a volume), because the worker reads uploaded files.
VOLUME ["/data"]
EXPOSE 8000
# Liveness for both roles: the API answers /api/health; the worker is alive
# while its process runs (docker/healthcheck.py decides from the command).
HEALTHCHECK --interval=15s --timeout=5s --start-period=30s --retries=5 \
    CMD ["python", "docker/healthcheck.py"]
CMD ["sh", "-c", "exec uvicorn --factory app.main:create_app --host 0.0.0.0 --port \"${PORT}\" --no-access-log"]
