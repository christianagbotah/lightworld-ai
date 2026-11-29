# ADR 0001: Monorepo layout with FastAPI as the single authoritative backend

Status: accepted (2026-11-29). Reviewers: architecture review by ChatGPT pending.

## Context

The P0 slice needs a Python/FastAPI service, a PostgreSQL schema with
migrations, and a responsive Next.js chat workspace, while the original
repository already carries the canonical `source_policy` contract and its
dependency-free test suite.

## Decision

1. Single Python package `src/lightworld_ai/` with subpackages `api`,
   `gateway`, `knowledge` (the original `source_policy.py` stays
   byte-identical at the package root, as do its canonical tests).
2. The repository is a light monorepo: backend (Python), `frontend/`
   (Next.js), `alembic/` migrations, `docs/`, CI in `.github/`.
3. **FastAPI is the only authoritative backend.** There is no TypeScript
   server and no serverless mirror: authentication, tenancy, quotas, source
   permissions, billing hooks and audit live exclusively in FastAPI. The
   frontend is a pure API client and cannot bypass the backend.
4. One root `pyproject.toml` + `requirements.txt` pins the backend; the
   frontend has its own `package.json` with a lockfile.

## Consequences

- No duplicate authorization logic to keep in sync (the architectural risk of
  a TypeScript mirror is designed out rather than patched).
- CI runs backend and frontend jobs independently; the frontend job only
  typechecks and lints, because all functional behaviour is verified through
  the FastAPI API contract test.
- The canonical unittest contract (`PYTHONPATH=src python -m unittest
  discover -s tests`) continues to run verbatim in CI.
