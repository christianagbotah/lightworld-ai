#!/usr/bin/env bash
# Development bootstrap: dev tables + synthetic fixture seeding, then API server.
# Production uses Alembic migrations and the reviewed approval workflow instead.
set -euo pipefail

cd "$(dirname "$0")/.."

export LIGHTWORLD_DATABASE_URL="${LIGHTWORLD_DATABASE_URL:-sqlite+aiosqlite:///./lightworld_dev.db}"

python3 scripts/bootstrap_dev.py

echo "Starting FastAPI (authoritative backend) on http://localhost:8000"
exec uvicorn lightworld_ai.api.app:create_app --factory --host 0.0.0.0 --port 8000
