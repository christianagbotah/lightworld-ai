#!/usr/bin/env bash
# Reproducible, independently executable verification for Lightworld AI.
#
# Runs every quality gate locally, without GitHub Actions (which are
# currently blocked by an account budget restriction):
#   1. backend unit + API + security/regression tests (pytest)
#   2. real-PostgreSQL integration tests incl. Alembic up/down reversibility
#   3. frontend typecheck (tsc --noEmit) and lint (eslint)
#   4. frontend production build (optional: VERIFY_BUILD=1)
#   5. dependency audit (pip-audit, if available)
#   6. security regression suites (tenant isolation, citation integrity)
#
# Usage: scripts/verify_all.sh
# Exit code: 0 iff every executed gate passes; skipped gates are reported.
set -uo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
PASS=()
FAIL=()
SKIP=()

step() { printf '\n\033[1m==> %s\033[0m\n' "$1"; }
ok()   { PASS+=("$1"); printf '\033[32mPASS %s\033[0m\n' "$1"; }
bad()  { FAIL+=("$1"); printf '\033[31mFAIL %s\033[0m\n' "$1"; }
skip() { SKIP+=("$1"); printf '\033[33mSKIP %s\033[0m\n' "$1"; }

step "1/6 backend test suite (unit, API, security, reliability, integrity)"
if timeout 900 python3 -m pytest tests -q --ignore=tests/integration; then
  ok "backend-tests"
else
  bad "backend-tests"
fi

step "2/6 PostgreSQL integration tests (migrations up/down, tenancy by raw SQL)"
if timeout 900 python3 -m pytest tests/integration -q; then
  ok "postgres-integration"
else
  bad "postgres-integration"
fi

step "3/6 frontend typecheck and lint"
if [ -d frontend ]; then
  cd frontend
  if bunx tsc --noEmit; then ok "frontend-typecheck"; else bad "frontend-typecheck"; fi
  if bun run lint; then ok "frontend-lint"; else bad "frontend-lint"; fi
  if [ "${VERIFY_BUILD:-0}" = "1" ]; then
    if bun run build; then ok "frontend-build"; else bad "frontend-build"; fi
  else
    skip "frontend-build (opt-in: VERIFY_BUILD=1)"
  fi
  cd "$ROOT"
else
  skip "frontend (not present)"
fi

step "4/6 dependency audit (pip-audit)"
if command -v pip-audit >/dev/null 2>&1; then
  if timeout 300 pip-audit --strict -r requirements.txt; then
    ok "dependency-audit"
  else
    bad "dependency-audit"
  fi
else
  skip "dependency-audit (pip-audit not installed)"
fi

step "5/6 security regression suites (explicit re-run)"
if timeout 600 python3 -m pytest tests/test_security_isolation.py \
      tests/test_citation_integrity.py tests/test_chat_reliability.py -q; then
  ok "security-regressions"
else
  bad "security-regressions"
fi

step "6/6 static gates (ruff + mypy)"
if timeout 300 python3 -m ruff check src tests scripts; then
  ok "ruff"
else
  bad "ruff"
fi
if timeout 300 python3 -m mypy; then
  ok "mypy"
else
  bad "mypy"
fi

printf '\n\033[1m================ VERIFICATION SUMMARY ================\033[0m\n'
printf 'passed: %d\n' "${#PASS[@]}"
printf 'failed: %d\n' "${#FAIL[@]}"
printf 'skipped: %d\n' "${#SKIP[@]}"
for p in "${PASS[@]}"; do printf '  + %s\n' "$p"; done
for f in "${FAIL[@]}"; do printf '  - %s\n' "$f"; done
for s in "${SKIP[@]}"; do printf '  ? %s\n' "$s"; done
printf '\nNo GitHub Actions minutes were used: every gate above is locally\n'
printf 'and independently reproducible.\n'
[ "${#FAIL[@]}" -eq 0 ] || exit 1
exit 0
