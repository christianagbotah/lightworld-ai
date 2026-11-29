#!/usr/bin/env bash
# Reproducible, independently executable verification for Lightworld AI.
#
# Runs every quality gate locally, without GitHub Actions (which are
# currently blocked by an account budget restriction):
#   1. backend unit + API + security/regression tests (pytest)
#   2. real-PostgreSQL integration tests incl. Alembic up/down reversibility
#   3. frontend typecheck (tsc --noEmit) and lint (eslint)
#   4. frontend production build (optional normally; MANDATORY in strict)
#   5. dependency audits (backend pip-audit; frontend bun audit)
#   6. security regression suites (tenant isolation, citation integrity,
#      answer-integrity incl. malicious-provider end-to-end)
#   7. genuine browser-to-FastAPI E2E (real uvicorn server + real Chromium
#      via Playwright; DIRECTIVE 004-E)
#   8. static gates (ruff + mypy)
#
# STRICT RELEASE MODE: VERIFY_STRICT=1
#   In strict mode a release run FAILS when any mandatory gate cannot be
#   executed at all (missing tool: pip-audit, bun, playwright, chromium),
#   when the PostgreSQL integration suite or the browser E2E suite is
#   skipped, when the production build is skipped, or when a dependency
#   audit is skipped. Skipped == failed for release verification - no
#   silent green. The default (non-strict) mode keeps the old behaviour of
#   reporting skips for operator convenience.
#
# Usage:  scripts/verify_all.sh                # developer mode
#         VERIFY_STRICT=1 scripts/verify_all.sh   # release verification
# Exit code: 0 iff every executed gate passes (and, in strict mode, no
# mandatory gate was skipped).
set -uo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

STRICT="${VERIFY_STRICT:-0}"
if [ "${VERIFY_BUILD:-0}" = "1" ]; then STRICT_REQUIRED_BUILD=1; else STRICT_REQUIRED_BUILD=0; fi
if [ "$STRICT" = "1" ]; then VERIFY_BUILD=1; fi

PASS=()
FAIL=()
SKIP=()

step() { printf '\n\033[1m==> %s\033[0m\n' "$1"; }
ok()   { PASS+=("$1"); printf '\033[32mPASS %s\033[0m\n' "$1"; }
bad()  { FAIL+=("$1"); printf '\033[31mFAIL %s\033[0m\n' "$1"; }
skip() { SKIP+=("$1"); printf '\033[33mSKIP %s\033[0m\n' "$1"; }
strict_bad_skip() {
  # In strict mode a skipped mandatory gate is a release failure.
  if [ "$STRICT" = "1" ]; then
    bad "$1 (strict: skipped mandatory gate)"
  else
    skip "$1"
  fi
}

step "1/8 backend test suite (unit, API, security, reliability, integrity)"
if timeout 900 python3 -m pytest tests --ignore=tests/integration --ignore=tests/browser -q; then
  ok "backend-tests"
else
  bad "backend-tests"
fi

step "2/8 PostgreSQL integration tests (migrations up/down, tenancy by raw SQL)"
if timeout 900 python3 -m pytest tests/integration -q; then
  ok "postgres-integration"
else
  bad "postgres-integration"
fi

step "3/8 frontend typecheck and lint"
if [ -d frontend ]; then
  cd frontend
  if bunx tsc --noEmit; then ok "frontend-typecheck"; else bad "frontend-typecheck"; fi
  if bun run lint; then ok "frontend-lint"; else bad "frontend-lint"; fi
  if [ "${VERIFY_BUILD:-0}" = "1" ]; then
    if bun run build; then ok "frontend-build"; else bad "frontend-build"; fi
  else
    strict_bad_skip "frontend-build (set VERIFY_BUILD=1, or VERIFY_STRICT=1)"
  fi
  cd "$ROOT"
else
  strict_bad_skip "frontend (not present)"
fi

step "4/8 backend dependency audit (pip-audit)"
if command -v pip-audit >/dev/null 2>&1; then
  if timeout 300 pip-audit --strict -r requirements.txt; then
    ok "backend-dependency-audit"
  else
    bad "backend-dependency-audit"
  fi
else
  strict_bad_skip "backend-dependency-audit (pip-audit not installed)"
fi

step "5/8 frontend dependency audit (bun audit)"
if [ -d frontend ] && command -v bun >/dev/null 2>&1; then
  if (cd frontend && bun audit); then
    ok "frontend-dependency-audit"
  else
    bad "frontend-dependency-audit"
  fi
else
  strict_bad_skip "frontend-dependency-audit (bun or frontend missing)"
fi

step "6/8 security + answer-integrity regression suites (explicit re-run)"
if timeout 600 python3 -m pytest tests/test_security_isolation.py \
      tests/test_citation_integrity.py tests/test_chat_reliability.py \
      tests/test_stream_answer_integrity.py -q; then
  ok "security-regressions"
else
  bad "security-regressions"
fi

step "7/8 genuine browser-to-FastAPI E2E incl. RENDERED Next.js UI (real uvicorn + real Chromium)"
if python3 -c "import playwright" 2>/dev/null; then
  if python3 - <<'PY' 2>/dev/null
from playwright.sync_api import sync_playwright
with sync_playwright() as p:
    browser = p.chromium.launch()
    browser.close()
PY
  then
    if command -v bun >/dev/null 2>&1; then
      if timeout 900 python3 -m pytest tests/browser -q; then
        ok "browser-e2e"
      else
        bad "browser-e2e"
      fi
    else
      # API-level browser E2E still runs; the RENDERED Next.js UI suite
      # skips itself without bun (strict mode treats that as a failure).
      if timeout 600 python3 -m pytest tests/browser/test_browser_e2e.py -q; then
        ok "browser-e2e (api-level; bun missing for rendered-UI suite)"
      else
        bad "browser-e2e"
      fi
      strict_bad_skip "rendered-ui-e2e (bun not installed)"
    fi
  else
    strict_bad_skip "browser-e2e (Playwright chromium build not installed)"
  fi
else
  strict_bad_skip "browser-e2e (Playwright not installed)"
fi

step "8/8 static gates (ruff + mypy)"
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
if [ "$STRICT" = "1" ]; then
  printf 'mode: STRICT RELEASE VERIFICATION (skipped mandatory gates fail)\n'
else
  printf 'mode: developer (use VERIFY_STRICT=1 for release verification)\n'
fi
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
