# Threat model v1 (P0 vertical slice)

Scope: the grounded-chat vertical slice (FastAPI authoritative backend,
Next.js frontend, PostgreSQL, deterministic provider, synthetic knowledge
fixtures). Owner: Lightworld Technologies Ltd. Status: initial engineering
view; professional security review still required before production.

## Assets

1. User credentials (emails, argon2id hashes), JWTs (HS256, short TTL).
2. Conversation content per tenant.
3. Source registry with license metadata and permission decisions.
4. Audit trail integrity.
5. Service availability.

## Trust boundaries

- Browser -> FastAPI (auth header, TLS in deployment).
- FastAPI -> PostgreSQL (internal network, least-privilege role).
- FastAPI -> optional external inference endpoint (opt-in only; disabled by
  default; carries user query text when enabled - documented, requires DPA-
  class review before production).
- Retrieval corpus -> model context (permission-filtered).

## Implemented mitigations (this slice)

| Threat | Mitigation | Evidence |
|---|---|---|
| Credential theft | argon2id hashes, no plaintext logs, 10-char minimum, fail-closed 401s | `security.py`, tests |
| Cross-tenant reads | tenant_id scoping on every session/message query; second-tenant 404s verified by tests and raw SQL | `routes_sessions.py`, integration tests |
| Unlicensed data use | fail-closed SourceApproval contract applied at retrieval AND approval time; retrieval-only default | `source_policy.py` (canonical), `knowledge/retrieval.py` |
| Uncontrolled model spend | deterministic offline provider default; external opt-in only; per-user chat rate limit | `gateway/registry.py`, `api/deps.py` |
| Abusive flooding | in-memory sliding-window limiter (per user, per minute) -> 429 | `api/deps.py`, chat rate-limit test |
| Injection into logs/errors | structured error envelope with request IDs, no secrets echoed | `api/app.py` |
| Prompt-injection via sources | answers composed by the deterministic provider only from approved chunks; no tool execution exists in this slice | `gateway/deterministic.py` |
| Misconfiguration in prod | environment validation refuses dev JWT secret and SQLite in production | `config.py` + tests |
| Undisclosed synthetic data | every synthetic source flagged in registry, API payload, answer text and UI | `SYNTHETIC_FIXTURES.md` |

## Known open risks (explicit, to be addressed)

1. **In-memory rate limiter** is per-process only; needs a durable quota
   service before multi-worker production (backlog P3).
2. **HS256 JWTs** rely on a shared secret; production should move to
   short-lived access tokens + refresh with rotation, or RS256 (P3).
3. **No refresh/recovery flows** (email verification, password reset) yet.
4. **No HTTPS termination** in this slice (deployment concern; documented).
5. **Corpus abuse**: prompt injection from retrieved text could influence an
   external provider once that is enabled; needs evaluation harness coverage
   before any promotion gate passes (P1-005).
6. **pgserver** is a dev/test convenience only; production runs a managed
   PostgreSQL.
7. Single-tenant-per-user model now; true multi-user tenants, RBAC and
   per-tenant quotas arrive with the commercial layer (P3).

## Detection and response

Audit events (`audit_events` table) capture registration and source
workflow actions with actor and request-scoped detail. No alerting pipeline
exists yet (P3). Incident response runbook: pending.
