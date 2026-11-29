# Execution checkpoint

Bootstrap: 2026-11-28. Project working title Lightworld AI; candidate model family Lumi. Names not cleared. No dataset, trained weights, inference provider, budget, or deployment authorized yet.

Implemented: repository foundation, architecture, prioritized backlog, implementation handoff and a fail-closed source permission contract. Evidence: dependency-free unit tests in tests/; CI workflow in .github/workflows/ci.yml.

Next: P0 reproducible full-stack setup and P1/P3 synthetic grounded chat vertical slice; then approved-source ingestion and model benchmark. Z.ai has not been invoked from this environment.

## 2026-11-29 - P0 foundation + grounded chat vertical slice (branch feat/p0-foundation-grounded-chat)

Context: the previously reported "116 files / four commits" were **not
present in any reachable environment** (GitHub holds only main; no local
feature branch existed). The implementation was therefore rebuilt from the
canonical main. What follows is the actual, verifiable state of this branch.

Implemented and verified on this branch:

1. Monorepo: FastAPI authoritative backend (ADR 0001), Next.js 15 frontend
   in `frontend/` (pure API client), Alembic migrations, pinned deps.
2. Auth (JWT/argon2id), tenant isolation, sessions CRUD, SSE streaming
   grounded chat with persisted citations, admin source approval workflow
   running through the canonical fail-closed `SourceApproval` contract,
   audit trail, per-user chat rate limit (in-memory placeholder).
3. Provider-independent gateway; deterministic offline provider default;
   optional external provider opt-in only; zero vendor SDKs (ADR 0002).
4. Hybrid retrieval (lexical + hashing-vector) over permission-checked
   synthetic fixtures only; fixtures labelled per docs/SYNTHETIC_FIXTURES.md.
5. Quality gates (executed, output captured):
   - canonical unittest: 4 tests OK
   - pytest: **55 passed** (incl. 4 real-PostgreSQL integration tests via
     embedded PostgreSQL 16 / pgserver; CI uses a postgres service)
   - ruff: clean; mypy: clean (25 files)
   - frontend: `tsc --noEmit` clean, eslint clean
   - `pip-audit -r requirements.txt`: **no known vulnerabilities**
     (initial pins had 30 advisories in pyjwt/pydantic-settings/starlette;
     pins upgraded to patched versions and re-verified)
6. Threat model v1 and dependency/license audit recorded in docs/.

Honest limits: no model trained; no verified Ghanaian data ingested (all
corpus content is labelled synthetic fixtures); no deployment; external
inference disabled; in-memory limiter is a P0 placeholder.

Next: P1-002 dataset registry hardening (versioning/provenance/integrity),
P1-004 hybrid retrieval upgrade path (real embeddings + pgvector), P1-005
Ghana evaluation harness, model/experiment manifests and promotion gates,
then approved-source ingestion after P1-001 verification.
