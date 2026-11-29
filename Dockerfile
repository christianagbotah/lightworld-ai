# Lightworld AI backend - production-shaped image (DIRECTIVE 006 Task 6).
# Multi-stage, non-root, health-checked. NOT yet deployed anywhere: the
# compose stack is for staging rehearsal only.

FROM python:3.12-slim AS builder

ENV PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /build
RUN apt-get update \
    && apt-get install -y --no-install-recommends build-essential \
    && rm -rf /var/lib/apt/lists/*

COPY pyproject.toml requirements.txt ./
COPY src ./src
COPY README.md ./
RUN pip install --prefix=/install .

FROM python:3.12-slim AS runtime

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    LIGHTWORLD_ENVIRONMENT=staging \
    LIGHTWORLD_DOCUMENTS_STORAGE_ROOT=/var/lib/lightworld/documents

WORKDIR /app

RUN apt-get update \
    && apt-get install -y --no-install-recommends curl \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --system lightworld \
    && useradd --system --gid lightworld --home /var/lib/lightworld lightworld \
    && mkdir -p /var/lib/lightworld/documents \
    && chown -R lightworld:lightworld /var/lib/lightworld

COPY --from=builder /install /usr/local
COPY alembic /app/alembic
COPY alembic.ini /app/alembic.ini
COPY scripts /app/scripts

USER lightworld

EXPOSE 8000

# Liveness: the cheap probe only. Readiness gating is done by the
# orchestrator against /api/v1/ready (see docs/PRODUCTION_READINESS.md).
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD curl -fsS http://127.0.0.1:8000/api/v1/health || exit 1

CMD ["uvicorn", "lightworld_ai.api.app:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000"]
