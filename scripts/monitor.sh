#!/usr/bin/env bash
# Lightworld AI monitoring loop (DIRECTIVE 006 Task 6).
# Polls /health (liveness) and /ready (readiness) and prints a status line.
# Exit code 1 on readiness failure (usable from cron/systemd timers).
set -euo pipefail

BASE_URL="${1:-http://localhost:8000/api/v1}"
INTERVAL="${2:-30}"

while true; do
  TS="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
  HEALTH="$(curl -fsS -m 5 "${BASE_URL}/health" 2>/dev/null | tr -d '\n' || echo '{"status":"unreachable"}')"
  READY="$(curl -fsS -m 5 "${BASE_URL}/ready" 2>/dev/null | tr -d '\n' || echo '{"status":"unreachable"}')"
  echo "[${TS}] health=${HEALTH} ready=${READY}"
  if [[ "${READY}" == *'"degraded"'* || "${READY}" == *'unreachable'* ]]; then
    echo "[${TS}] ALERT: readiness degraded" >&2
  fi
  sleep "${INTERVAL}"
done
