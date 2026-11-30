#!/usr/bin/env bash
# Lightworld AI comprehensive UAT driver (DIRECTIVE 009 Task 7).
# Executes the USER-ACCEPTANCE journey against a RUNNING staging stack:
#   1. platform health + readiness gates
#   2. registration + login + token issue
#   3. a grounded chat turn (SSE with route + done frames)
#   4. document upload + provider-backed question answering
#   5. billing plans catalogue (sandbox-only: no paid activation)
# Every check records PASS/FAIL with evidence into deploy/uat/<stamp>/.
# Exit code 0 only when every automated UAT check passes.
#
# The full browser-to-API end-to-end journeys (real browser: register,
# login, streaming conversation, abstention, attachments, capability
# panel) are covered by the hosted CI browser suite (tests/browser) -
# this driver records them as referenced evidence, never re-executed.
set -euo pipefail

BASE_URL="${1:-http://localhost:8000/api/v1}"
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
OUT_DIR="deploy/uat/${STAMP}"
mkdir -p "${OUT_DIR}"

record() {  # record <name> <status> <detail>
  printf '%s|%s|%s\n' "${1}" "${2}" "${3}" >> "${OUT_DIR}/results.txt"
  echo "[${2}] ${1} - ${3}"
}

check() {  # check <name> <url-path>
  local name="$1" path="$2" payload status detail
  payload="$(mktemp)"
  if curl -fsS -m 10 "${BASE_URL}${path}" >"${payload}" 2>"${OUT_DIR}/${name}.err"; then
    status="PASS"
    detail="$(head -c 200 "${payload}")"
    cp "${payload}" "${OUT_DIR}/${name}.json"
  else
    status="FAIL"
    detail="$(head -c 200 "${OUT_DIR}/${name}.err")"
  fi
  rm -f "${payload}"
  record "${name}" "${status}" "${detail}"
}

echo "== Lightworld AI UAT ${STAMP} against ${BASE_URL} =="
echo "Evidence directory: ${OUT_DIR}"

# --- 1. Health and readiness gates --------------------------------------
check "health" "/health"
check "ready" "/ready"

# --- 2. Registration + login --------------------------------------------
UAT_EMAIL="uat-${STAMP}@example.com"
UAT_PASSWORD="UatPassword123!"
REGISTER_PAYLOAD="${OUT_DIR}/register.json"
if curl -fsS -m 10 -X POST "${BASE_URL}/auth/register" \
    -H "Content-Type: application/json" \
    -d "{\"email\":\"${UAT_EMAIL}\",\"password\":\"${UAT_PASSWORD}\",\"display_name\":\"UAT Runner\"}" \
    >"${REGISTER_PAYLOAD}" 2>"${OUT_DIR}/register.err"; then
  record "register" "PASS" "account created (evidence: ${REGISTER_PAYLOAD})"
else
  record "register" "FAIL" "registration failed (see ${OUT_DIR}/register.err)"
fi

LOGIN_PAYLOAD="${OUT_DIR}/login.json"
TOKEN=""
if curl -fsS -m 10 -X POST "${BASE_URL}/auth/login" \
    -H "Content-Type: application/json" \
    -d "{\"email\":\"${UAT_EMAIL}\",\"password\":\"${UAT_PASSWORD}\"}" \
    >"${LOGIN_PAYLOAD}" 2>"${OUT_DIR}/login.err"; then
  TOKEN="$(python3 -c 'import json;print(json.load(open("'"${LOGIN_PAYLOAD}"'"))["access_token"])' 2>/dev/null || true)"
fi
if [[ -n "${TOKEN}" ]]; then
  record "login" "PASS" "access token issued for ${UAT_EMAIL}"
else
  record "login" "FAIL" "no access token (see ${OUT_DIR}/login.err)"
fi

if [[ -n "${TOKEN}" ]]; then
  AUTH="Authorization: Bearer ${TOKEN}"

  # --- 3. A grounded chat turn (SSE frames) ----------------------------
  SESSION_PAYLOAD="${OUT_DIR}/session.json"
  curl -fsS -m 10 -X POST "${BASE_URL}/sessions" \
    -H "${AUTH}" -H "Content-Type: application/json" -d '{}' \
    >"${SESSION_PAYLOAD}" 2>"${OUT_DIR}/session.err" || true
  SESSION_ID="$(python3 -c 'import json;print(json.load(open("'"${SESSION_PAYLOAD}"'"))["session_id"])' 2>/dev/null || true)"
  if [[ -n "${SESSION_ID}" ]]; then
    record "session-create" "PASS" "session ${SESSION_ID}"
    CHAT_OUT="${OUT_DIR}/chat.sse"
    if curl -fsS -m 60 -X POST "${BASE_URL}/chat" -H "${AUTH}" \
        -H "Content-Type: application/json" \
        -d "{\"session_id\":\"${SESSION_ID}\",\"message\":\"What does the approved fixture say about cocoa throughput?\"}" \
        >"${CHAT_OUT}" 2>"${OUT_DIR}/chat.err"; then
      if grep -q "^event: route" "${CHAT_OUT}" && grep -q "^event: done" "${CHAT_OUT}"; then
        record "chat-stream" "PASS" "route + done frames present (evidence: ${CHAT_OUT})"
      else
        record "chat-stream" "FAIL" "SSE stream missing route/done frames (evidence: ${CHAT_OUT})"
      fi
    else
      record "chat-stream" "FAIL" "chat request failed (see ${OUT_DIR}/chat.err)"
    fi
  else
    record "session-create" "FAIL" "session creation failed (see ${OUT_DIR}/session.err)"
    record "chat-stream" "SKIP" "no session"
  fi

  # --- 4. Document upload + provider-backed QA -------------------------
  # POSIX-portable upload via a temp file (process substitution is not
  # portable across the CI shell).
  DOC_OUT="${OUT_DIR}/document.json"
  printf '%s' "The regional warehouse recorded 1,200 bags of rice for the season and 14 districts covered under the distribution plan." > "${OUT_DIR}/uat-doc.txt"
  if curl -fsS -m 30 -X POST "${BASE_URL}/documents" -H "${AUTH}" \
      -F "file=@${OUT_DIR}/uat-doc.txt;type=text/plain" \
      >"${DOC_OUT}" 2>"${OUT_DIR}/document.err"; then
    DOC_ID="$(python3 -c 'import json;print(json.load(open("'"${DOC_OUT}"'"))["document_id"])' 2>/dev/null || true)"
    record "document-upload" "PASS" "document ${DOC_ID} ready (evidence: ${DOC_OUT})"
    QA_OUT="${OUT_DIR}/document-qa.json"
    if curl -fsS -m 30 -X POST "${BASE_URL}/documents/${DOC_ID}/question" -H "${AUTH}" \
        -H "Content-Type: application/json" \
        -d '{"question":"How many bags of rice were recorded?"}' \
        >"${QA_OUT}" 2>"${OUT_DIR}/document-qa.err"; then
      record "document-qa" "PASS" "provider-backed QA answered (evidence: ${QA_OUT})"
    else
      record "document-qa" "FAIL" "document QA failed (see ${OUT_DIR}/document-qa.err)"
    fi
  else
    record "document-upload" "FAIL" "upload failed (see ${OUT_DIR}/document.err)"
    record "document-qa" "SKIP" "no document"
  fi

  # --- 5. Billing plans catalogue (sandbox-only) ------------------------
  check "billing-plans" "/billing/plans"
else
  record "session-create" "SKIP" "no auth token"
  record "chat-stream" "SKIP" "no auth token"
  record "document-upload" "SKIP" "no auth token"
  record "document-qa" "SKIP" "no auth token"
  record "billing-plans" "SKIP" "no auth token"
fi

# --- 6. Referenced evidence: hosted browser E2E (CI) -------------------
record "browser-e2e-suite" "REFERENCED" \
  "hosted CI browser suite (tests/browser) covers register, login, streaming conversation, abstention, attachment upload, capability panel in a real browser"

# --- Summary --------------------------------------------------------------
PASS="$(grep -c '|PASS|' "${OUT_DIR}/results.txt" || true)"
FAIL="$(grep -c '|FAIL|' "${OUT_DIR}/results.txt" || true)"
{
  echo "uat_stamp: ${STAMP}"
  echo "base_url: ${BASE_URL}"
  echo "passed: ${PASS}"
  echo "failed: ${FAIL}"
  echo "sizing_model: see scripts/resource_sizing.py"
} > "${OUT_DIR}/summary.txt"
echo ""
echo "== UAT complete: ${PASS} passed, ${FAIL} failed. Evidence: ${OUT_DIR} =="
if [[ "${FAIL}" -gt 0 ]]; then
  exit 1
fi
exit 0
