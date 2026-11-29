# Staging rehearsal record (DIRECTIVE 007 Task 8)

Status: rehearsal infrastructure VERIFIED; production deployment remains
BLOCKED (unchanged). Nothing in this document authorizes a production
deploy - the release gates in `docs/PRODUCTION_READINESS.md` stay in
force.

## What the rehearsal covers and how

| Rehearsal item | Mechanism | Evidence |
|---|---|---|
| Clean database migrations | `.github/workflows/staging-rehearsal.yml` runs `alembic upgrade head` against a FRESH PostgreSQL 17 container in hosted CI | workflow run on this branch; local equivalent below |
| Migration rollback | `alembic downgrade -1` then `upgrade head` in the same workflow; the PostgreSQL integration suite additionally verifies `downgrade base -> upgrade head` reversibility | `tests/integration` locally: 10 passed |
| Non-root containers | the rehearsal verifies `id -u != 0` inside the API container (`USER lightworld` in the Dockerfile) | hosted rehearsal run |
| Document storage permissions | write/delete probe on `/var/lib/lightworld/documents` as the application user, backed by a dedicated volume | hosted rehearsal run |
| Health and readiness | `/api/v1/health` and `/api/v1/ready` probes against the running container | hosted rehearsal run |
| Network bindings / frontend-backend connectivity | frontend container answers on :3000 while the API serves :8000 on the same docker network; the authenticated API journey exercises the full backend path | hosted rehearsal run |
| Backup + restoration | `pg_dump` + document-store archive + sha256 manifest (mirrors `scripts/backup.sh`), then DROP DATABASE, restore from the dump, and verify the pre-backup credentials authenticate | hosted rehearsal run |
| End-to-end application tests | authenticated register/login/workspaces journey against the real container; the CI pipeline additionally runs the full SQLite suite (506 tests), 10 real-PostgreSQL integration tests and 8 Playwright browser tests on every push | hosted CI runs |
| Rollback (application) | images are versioned by git SHA; `scripts/rollback.sh` re-deploys a previous tag after a fresh backup - semantics exercised by the backup step and the migration rollback above | scripts + hosted run |

## Local rehearsal (no Docker on the dev machine)

The local environment has no Docker daemon, so the container-level checks
run in HOSTED CI (an isolated GitHub Actions runner). The database-level
rehearsal was executed locally against REAL PostgreSQL (embedded
`pgserver` binaries, not a mock):

```
$ PYTHONPATH=src python -m pytest tests/integration
10 passed
```

This covers: `alembic upgrade head` from an empty database, the full
authenticated API journey over PostgreSQL, tenant isolation verified with
raw SQL, and `downgrade base -> upgrade head` reversibility. The new
DIRECTIVE 007 schema (0009 code projects, 0010 research workflow, 0011
media jobs, 0012 agent tasks) is inside that verified chain.

## Honest gaps (explicit)

* Container-level verification (non-root uid, storage permissions,
  containerized backup/restore, frontend connectivity) is exercised ONLY
  in hosted CI - the local dev machine has no Docker daemon. The workflow
  re-runs on every push to `main` and on demand.
* The compose stack binds :8000/:3000 for rehearsal only. No production
  VPS deployment has occurred; production remains blocked pending the
  resource and deployment review named in DIRECTIVE 007 Task 8.
* The rehearsal uses DISPOSABLE data only (`rehearsal@example.invalid`);
  no customer data exists anywhere in the rehearsal environment.
