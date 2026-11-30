# Controlled-beta deployment package (DIRECTIVE 011 Task 6)

This directory is a candidate deployment package for an actual isolated beta
environment. It complements (never replaces) the staging rehearsal in
`../staging_journey/` and the production gates in
`docs/PRODUCTION_READINESS.md`.

## What is in this package

| Artifact | Purpose |
| --- | --- |
| `docker-compose.beta.yml` | Isolated beta stack overlay: hardened defaults (non-root, resource budgets, health-gated ordering), separate data volumes and network from staging. |
| `nginx/beta.conf` | Reverse proxy: TLS termination, security headers, request-size and rate limits, proxy hardening. Certificates are NOT in the repository - the operator mounts them (see `RUNBOOK.md`). |
| `RUNBOOK.md` | Deployment, backup, restore and ROLLBACK procedures as operator steps (extends `scripts/backup.sh` and `scripts/monitor.sh`). |
| `RESOURCE_BUDGETS.md` | The measured budgets a beta host must satisfy BEFORE deployment - including the explicit gate that the SHARED VPS is not deployed to until capacity and model-serving requirements are reviewed. |

## Non-negotiable deployment rules

1. **Non-root containers** - both images already run as dedicated users
   (`lightworld`, `nextjs`); the compose overlay sets `read_only: true`
   root filesystems with explicit writable tmpfs/volume paths.
2. **TLS only** - beta traffic terminates at nginx with certificates the
   operator provisions; HTTP is redirected. No self-signed exceptions.
3. **Secrets** - every secret comes from the environment file the
   operator creates on the host (never committed, never baked into an
   image). The compose file REFUSES to start with placeholders missing.
4. **Live payments stay disabled** - beta runs with the sandbox payment
   provider; the Hubtel production gates in `billing/compliance.py`
   remain closed. Nothing in this package opens them.
5. **Backups before rollout** - the runbook's first step for every
   rollout is a verified backup (`scripts/backup.sh` + manifest check);
   rollback requires a restore rehearsal to have passed.
6. **Capacity gate** - `RESOURCE_BUDGETS.md` must be signed off with
   measured numbers before any deployment; the shared VPS is excluded
   until its model-serving capacity is actually measured.

**Blocking:** no signed host capacity review, access-control verification, model-serving configuration or complete beta-overlay rehearsal yet. Not a deploy authorization.
