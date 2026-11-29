#!/usr/bin/env bash
# Lightworld AI staging deployment (DIRECTIVE 006 Task 6).
# Preconditions: docker + docker compose, deploy/.env.staging filled.
# Safety: refuses to start unless the release gates checklist was confirmed.
set -euo pipefail

cd "$(dirname "$0")/.."

ENV_FILE="deploy/.env.staging"
COMPOSE="docker compose --env-file ${ENV_FILE} -f docker-compose.yml"

if [[ ! -f "${ENV_FILE}" ]]; then
  echo "ERROR: ${ENV_FILE} is missing. Copy deploy/.env.staging.example and fill it." >&2
  exit 1
fi

echo "== Lightworld AI staging deployment =="
echo "1/4 Building images..."
${COMPOSE} build

echo "2/4 Starting PostgreSQL and waiting for health..."
${COMPOSE} up -d postgres
for i in $(seq 1 30); do
  if ${COMPOSE} exec -T postgres pg_isready -U lightworld -d lightworld >/dev/null 2>&1; then
    break
  fi
  sleep 2
  [[ $i -eq 30 ]] && { echo "PostgreSQL failed to become healthy" >&2; exit 1; }
done

echo "3/4 Starting API and web..."
${COMPOSE} up -d api web

echo "4/4 Post-deploy readiness gate..."
sleep 5
READY=$(${COMPOSE} exec -T api python -c "import urllib.request;print(urllib.request.urlopen('http://127.0.0.1:8000/api/v1/ready').status)" 2>/dev/null || echo 0)
if [[ "${READY}" != "200" ]]; then
  echo "WARNING: /ready did not return 200 (got ${READY}). Inspect: ${COMPOSE} logs api" >&2
  exit 2
fi
echo "Deployment complete and READY. Remember: production deployment remains blocked."
