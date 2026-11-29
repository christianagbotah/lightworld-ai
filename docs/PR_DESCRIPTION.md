# P0 foundation + end-to-end grounded chat vertical slice

Branch: `feat/p0-foundation-grounded-chat` (based on canonical `origin/main`).

## What this delivers

**P0 infrastructure (backlog P0 items 3-6) plus the P1/P3 vertical slice
from the implementation brief**: a working, tested, end-to-end grounded chat
product backed by the FastAPI authoritative service, with the original
fail-closed source-permission contract wired into the live retrieval path.

### Backend (FastAPI - authoritative)
- App factory with request IDs, structured error envelopes, CORS, fail-closed
  config validation (production refuses dev secrets/SQLite).
- JWT auth (argon2id password hashing; register/login/me), per-user
  tenant isolation on all session/message queries.
- Conversation CRUD with full tenant scoping.
- **Streaming grounded chat (SSE over POST)**: delta / citation / done
  frames; assistant messages persist with the citations actually emitted.
- Admin: candidate-source registration + approve/deny workflow that runs
  through the **canonical `SourceApproval` contract** (fail-closed:
  missing reviewer/license evidence leaves the source non-retrievable), plus
  an audit trail and explicit synthetic-fixture seeding.
- PostgreSQL schema + Alembic migration `0001_initial` (canonical for
  production; reversible downgrade tested).

### Provider-independent model gateway
- `ChatProvider` async event interface; **deterministic offline provider is
  the default** - reproducible, abstains without approved context, labels
  synthetic passages in every grounded answer.
- Optional OpenAI-compatible external provider is **opt-in only** (explicit
  settings, fail-closed validation), intended for self-hosted open-weight
  inference. **No vendor SDK anywhere** (see docs/DEPENDENCIES.md audit).

### Ghana knowledge engine
- Hybrid retrieval (lexical TF-IDF-style + deterministic hashing-vector
  cosine, weighted rank fusion) over permission-checked approved sources;
  every candidate chunk's source must pass `SourceApproval.permits(Use.RETRIEVAL)`.
- Synthetic fixtures ONLY (clearly labelled; `example.invalid` URLs;
  fictional values; retrieval-only permission). No verified Ghanaian data is
  claimed anywhere.

### Frontend (Next.js 15 + TS strict)
- Responsive accessible chat workspace: history sidebar, streaming chat with
  citation chips/cards, sources panel with **SYNTHETIC FIXTURE badges**,
  settings, onboarding, empty/error states, dark mode, mobile drawers.
- Pure API client to FastAPI (no backend logic in frontend, no auth bypass).

### CI / quality gates (all green, evidence below)
- Canonical unittest suite (unchanged, 4 tests).
- 55 pytest tests: unit (provider, retrieval, permissions, config), API
  (auth/sessions/chat/sources/admin), E2E authenticated journey + frontend
  contract, and **4 real-PostgreSQL integration tests** (Alembic
  upgrade/downgrade, full API journey, tenant isolation verified by raw SQL).
- ruff clean, mypy clean (25 files), frontend `tsc --noEmit` and eslint
  clean.
- `pip-audit -r requirements.txt`: **No known vulnerabilities** (initial
  pins had 30 advisories in pyjwt/pydantic-settings/starlette; all pins were
  upgraded to patched versions and re-verified).

## Honesty statements

- No model has been trained. Nothing here is a trained-model claim.
- No real Ghanaian data has been ingested; all retrieval corpus content is
  labelled synthetic fixtures pending P1-001/P1-002 verified permissions.
- The external provider is disabled by default and untested-by-design; the
  deterministic provider is the only default.
- Deployment: none. Paid services: none. Credentials in Git: none.

## Reviewer notes (requested focus)

1. Enforcement point of the fail-closed permission contract (retrieval +
   admin approval path).
2. Tenant isolation coverage (API tests + raw-SQL integration test).
3. SSE contract vs. frontend `src/lib/sse.ts` parsing.
4. Alembic migration vs. ORM models consistency.
5. Threat model v1 open risks (docs/THREAT_MODEL.md) - especially the
   in-memory rate limiter placeholder.

## How to verify locally

```sh
pip install -r requirements.txt
PYTHONPATH=src python -m unittest discover -s tests -v
PYTHONPATH=src python -m pytest tests -v     # real-PG integration incl. (pgserver or LIGHTWORLD_TEST_POSTGRES_DSN)
ruff check src tests scripts alembic && mypy
cd frontend && bun install && bunx tsc --noEmit && bun run lint
bash scripts/dev.sh   # API on :8000, then bun run dev in frontend/
```
