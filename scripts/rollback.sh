#!/usr/bin/env bash
# Lightworld AI rollback (DIRECTIVE 006 Task 6).
# Images are versioned by git SHA; rollback = re-deploy the previous tag.
# Data safety: run scripts/backup.sh BEFORE any rollback.
set -euo pipefail

cd "$(dirname "$0")/.."

PREVIOUS_TAG="${1:?usage: scripts/rollback.sh <previous-git-sha>}"
ENV_FILE="deploy/.env.staging"
COMPOSE="docker compose --env-file ${ENV_FILE} -f docker-compose.yml"

echo "== Lightworld AI rollback to ${PREVIOUS_TAG} =="
echo "1/3 Verify the previous image still exists locally..."
docker image inspect "lightworld-ai-api:${PREVIOUS_TAG}" >/dev/null \
  || { echo "image lightworld-ai-api:${PREVIOUS_TAG} missing; rebuild it: git checkout ${PREVIOUS_TAG} && docker build -t lightworld-ai-api:${PREVIOUS_TAG} ." >&2; exit 1; }

echo "2/3 Backing up current state before rollback..."
scripts/backup.sh deploy/backups/pre-rollback-$(date -u +%Y%m%dT%H%M%SZ)

echo "3/3 Re-deploying the previous images..."
${COMPOSE} down
${COMPOSE} up -d
echo "Rollback deployed. Re-run the readiness gate: curl -fsS http://localhost:8000/api/v1/ready"
