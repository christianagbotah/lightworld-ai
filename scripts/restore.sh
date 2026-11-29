#!/usr/bin/env bash
# Lightworld AI restore (DIRECTIVE 006 Task 6): verifies the manifest, then
# restores PostgreSQL and the document store into the staging stack.
# DANGER: replaces current data. Point it at a rehearsal stack first.
set -euo pipefail

cd "$(dirname "$0")/.."

BACKUP_DIR="${1:?usage: scripts/restore.sh <backup-dir>}"
ENV_FILE="deploy/.env.staging"
COMPOSE="docker compose --env-file ${ENV_FILE} -f docker-compose.yml"

echo "== Lightworld AI restore from ${BACKUP_DIR} =="
echo "1/3 Verifying manifest..."
(cd "${BACKUP_DIR}" && sha256sum -c SHA256SUMS.txt)

echo "2/3 Restoring PostgreSQL (drops and recreates the schema)..."
${COMPOSE} exec -T postgres psql -U lightworld -d postgres -c "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname='lightworld' AND pid <> pg_backend_pid();" >/dev/null
${COMPOSE} exec -T postgres psql -U lightworld -d postgres -c "DROP DATABASE IF EXISTS lightworld;" \
  && ${COMPOSE} exec -T postgres psql -U lightworld -d postgres -c "CREATE DATABASE lightworld;"
gunzip -c "${BACKUP_DIR}/db.sql.gz" | ${COMPOSE} exec -T postgres psql -U lightworld -d lightworld -q

echo "3/3 Restoring the document store..."
gunzip -c "${BACKUP_DIR}/documents.tar.gz" | ${COMPOSE} exec -T api sh -c "rm -rf /var/lib/lightworld/documents && tar -C /var/lib/lightworld -xzf -"

echo "Restore complete. Re-run the readiness gate before serving traffic."
