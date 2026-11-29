# Lightworld AI (working title)

Ghana-first AI research and commercial platform by Lightworld Technologies Ltd.
Our goal is to build a measurable Ghana-specialized, commercially deployable model and a multimodal product, progressively reducing reliance on external model providers.

This repository now contains the engineering foundation **and** the first
end-to-end grounded-chat vertical slice (FastAPI authoritative backend,
PostgreSQL schema + Alembic migrations, provider-independent model gateway,
permission-checked Ghana knowledge engine with clearly-labelled synthetic
fixtures, and a responsive Next.js chat workspace), plus the post-review
research foundation: bound evaluation runs with full research-integrity
binding, LumiBench-GH (the Ghana-specific 19-domain benchmark framework) and
a reproducible, explicitly-not-activated training infrastructure.

## Status (honest)

- FastAPI backend: implemented and tested (auth, tenancy, sessions, streaming
  grounded chat with citations, admin source workflow, audit trail).
- PostgreSQL: schema via Alembic migration 0001; real-PgreSQL integration
  tests pass locally (embedded PostgreSQL 16) and in CI (service container).
- Model gateway: provider-independent; the **deterministic offline provider
  is the default**; optional external OpenAI-compatible inference is
  opt-in-only via explicit settings. **No vendor SDK is used anywhere.**
- Knowledge engine: hybrid retrieval (lexical + hashing-vector) over the
  **synthetic fixtures only**; every fixture is explicitly labelled and can
  never be presented as verified Ghanaian data. Verified sources enter only
  through the reviewed approval workflow (P1-001/P1-002).
- Security model (post-review): platform administrators, tenant owners and
  ordinary members are strictly separated; public registration can never
  grant platform administration; reviewer identity always derives from the
  authenticated principal; global records are platform-personnel only.
- Research integrity: evaluation runs bind to the exact model identifier,
  immutable artifact hash and version, dataset id/version/hash, benchmark
  version and execution configuration; synthetic-only evidence can never
  qualify a model for production deployment.
- LumiBench-GH: Lightworld's Ghana-specific benchmark covering 19 domains
  with versioned, provenance-tracked items and deterministic scoring;
  synthetic and verified items are strictly separated (docs/LUMIBENCH.md).
- Training infrastructure: reproducible, provider-independent plans (LoRA/
  QLoRA, memory estimation, checkpoints, model cards, quantization export) -
  **not activated**: no GPU has been used and no training has been performed
  (docs/TRAINING_INFRASTRUCTURE.md).
- No model has been trained. No production deployment exists. No paid
  external API is used. Nothing here should be read as a trained-model claim.

## Start here

- [Architecture and guardrails](docs/ARCHITECTURE.md)
- [Execution backlog](docs/EXECUTION_BACKLOG.md)
- [Execution checkpoint](docs/CHECKPOINT.md)
- [Implementation brief for Z.ai](docs/IMPLEMENTATION_BRIEF.md)
- [Dependencies, licenses and security audit](docs/DEPENDENCIES.md)
- [Threat model v1](docs/THREAT_MODEL.md)
- [Synthetic fixture policy](docs/SYNTHETIC_FIXTURES.md)
- [ADR 0001: monorepo and FastAPI authority](docs/ADR/0001-monorepo-and-fastapi-authority.md)
- [ADR 0002: provider-independent model gateway](docs/ADR/0002-model-gateway-provider-independence.md)
- [Pull request description](docs/PR_DESCRIPTION.md)

## Repository layout

```
alembic/                  Alembic migrations (canonical schema for production)
src/lightworld_ai/        Python package
  api/                    FastAPI app factory, routes, schemas, deps (auth/tenancy/limits)
  gateway/                Provider-independent chat/embedding interfaces
    deterministic.py      Offline deterministic provider (default; test-safe)
    external.py           OPTIONAL OpenAI-compatible HTTP provider (opt-in only)
  knowledge/              Ghana knowledge engine: fixtures, registry, retrieval
  source_policy.py        CANONICAL fail-closed permission contract (unchanged)
  models.py, db.py, security.py, config.py
tests/                    pytest suite (unit, API, e2e, real-PG integration)
frontend/                 Next.js 15 TypeScript chat workspace (talks to FastAPI)
scripts/                  dev.sh, bootstrap_dev.py
docs/                     Canonical documentation
requirements.txt          Pinned runtime dependencies (audited)
```

## Running locally

Backend (FastAPI is authoritative):

```sh
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
bash scripts/dev.sh            # creates dev tables, seeds synthetic fixtures, serves :8000
```

Frontend:

```sh
cd frontend
bun install
NEXT_PUBLIC_BACKEND_URL=http://localhost:8000 bun run dev
```

Configuration is environment-driven with fail-closed production rules
(`LIGHTWORLD_*` variables; see `src/lightworld_ai/config.py`).

## Tests and quality gates

```sh
PYTHONPATH=src python -m unittest discover -s tests -v   # canonical suite (unchanged)
PYTHONPATH=src python -m pytest tests -v                  # full suite incl. real-PG integration
ruff check src tests scripts alembic
mypy
pip-audit -r requirements.txt
cd frontend && bunx tsc --noEmit && bun run lint
```

The integration tests need a real PostgreSQL: set
`LIGHTWORLD_TEST_POSTGRES_DSN=postgresql+psycopg://user:pass@host:5432/db`
(CI provides a postgres:16 service container; locally `pip install pgserver`
gives an embedded real PostgreSQL).

No real customer records, credentials, copyrighted corpora, model weights or large datasets belong in Git. Model and data licenses must be reviewed before commercial use. No paid services or production deployments are authorized by this repository.
