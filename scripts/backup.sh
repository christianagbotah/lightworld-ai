#!/usr/bin/env bash
# Lightworld AI backup (DIRECTIVE 006 Task 6): PostgreSQL dump + document
# store archive + sha256 manifest. Restore is exercised by scripts/restore.sh
# - a backup that has never been restored is not a backup.
set -euo pipefail

cd "$(dirname "$0")/.."

ENV_FILE="deploy/.env.staging"
COMPOSE="docker compose --env-file ${ENV_FILE} -f docker-compose.yml"
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
DEST="${1:-deploy/backups/${STAMP}}"

mkdir -p "${DEST}"

echo "== Lightworld AI backup ${STAMP} -> ${DEST} =="
echo "1/3 Dumping PostgreSQL..."
${COMPOSE} exec -T postgres pg_dump -U lightworld -d lightworld | gzip > "${DEST}/db.sql.gz"

echo "2/3 Archiving the document store..."
${COMPOSE} exec -T api tar -C /var/lib/lightworld -czf - documents | gzip > "${DEST}/documents.tar.gz"

echo "3/3 Writing manifest..."
# sha256sum -c compatible manifest (checksum lines ONLY - any other line
# makes `sha256sum -c` fail; the rehearsal caught exactly that).
{
  echo "$(sha256sum "${DEST}/db.sql.gz" | cut -d' ' -f1)  db.sql.gz"
  echo "$(sha256sum "${DEST}/documents.tar.gz" | cut -d' ' -f1)  documents.tar.gz"
} > "${DEST}/SHA256SUMS.txt"

cat "${DEST}/SHA256SUMS.txt"
echo "Backup complete. Store ${DEST} off-host; verify with scripts/restore.sh."
