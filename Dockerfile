# syntax=docker/dockerfile:1
#
# One image for every part of the Lead Qualification Agent. The start command picks the role:
#
#   API (+ web app)  the default command below (uvicorn, port 8000; serves frontend/dist
#                    when APP_ENV=production)
#   worker           celery -A app.jobs.celery_app:celery worker --loglevel=INFO
#                      --pool=prefork --concurrency=2 --hostname=lqa-worker@%h
#   scheduler        celery -A app.jobs.celery_app:celery beat --loglevel=INFO
#                      --schedule=/tmp/celerybeat-schedule        (run exactly ONE copy)
#   migrations       python scripts/migrate.py upgrade             (runs, then exits)
#
# No settings or secrets are inside the image: they come from environment variables
# (Azure: Key Vault). Without APP_ENV it runs as "development", where WhatsApp and email only
# ever go to test numbers / addresses.
#
# Build:  docker build -t lqa .

ARG PYTHON_IMAGE=python:3.12-slim-bookworm
ARG NODE_IMAGE=node:22-bookworm-slim
ARG UV_IMAGE=ghcr.io/astral-sh/uv:0.11

# ---- 1. Web app: frontend/dist ------------------------------------------------------------
FROM ${NODE_IMAGE} AS frontend
WORKDIR /app/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
# Source maps are left out of the image: they would publish the source code
RUN npm run build && find dist -name "*.map" -delete

# ---- 2. Backend packages: exact versions from uv.lock, without the dev tools ---------------
FROM ${UV_IMAGE} AS uv
FROM ${PYTHON_IMAGE} AS packages
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/app/backend/.venv
WORKDIR /app/backend
COPY backend/pyproject.toml backend/uv.lock backend/.python-version ./
RUN uv sync --locked --no-dev --no-install-project

# ---- 3. The image that runs ----------------------------------------------------------------
FROM ${PYTHON_IMAGE} AS runtime
RUN groupadd --system --gid 10001 lqa \
    && useradd --system --uid 10001 --gid lqa --home-dir /app --no-create-home \
       --shell /usr/sbin/nologin lqa
ENV PATH=/app/backend/.venv/bin:$PATH \
    PYTHONPATH=/app/backend \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    LOG_FILE= \
    WEB_CONCURRENCY=2
WORKDIR /app
# Same folder layout as the project, so every path in the code works unchanged
COPY --from=packages /app/backend/.venv backend/.venv
COPY backend/alembic.ini backend/pyproject.toml backend/
COPY backend/migrations backend/migrations
COPY backend/app backend/app
COPY scripts/*.py scripts/
COPY sql sql
COPY --from=frontend /app/frontend/dist frontend/dist
RUN python -m compileall -q backend/app scripts \
    && mkdir -p uploads && chown lqa:lqa uploads
USER lqa
EXPOSE 8000
CMD ["uvicorn", "app.main:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000", \
     "--proxy-headers", "--forwarded-allow-ips", "*", "--timeout-graceful-shutdown", "20"]
