# Lightworld AI — Production Readiness Runbook

**Status: STAGING PREPARATION ONLY.** Nothing in this repository is deployed
to production, and production deployment stays BLOCKED until every gate in
this document is green and signed off. This runbook (DIRECTIVE 006 Task 6)
packages the operations layer — Docker packaging, staging configuration,
health checks, deployment, backup, monitoring, rollback, rate limiting and
secure configuration management — so that the eventual production cutover is
a rehearsed procedure rather than an improvisation.

---

## 1. Release gates (all mandatory, in order)

| # | Gate | Evidence required | Status |
|---|------|-------------------|--------|
| 1 | Hosted CI green | GitHub Actions run on the release branch: all backend tests, PostgreSQL integration, browser E2E, research verification, lint, typecheck, audit | enforced by CI |
| 2 | No skipped-test claims | The CI summary lists every gate that RAN; any skipped suite is listed as skipped, never as success | enforced by CI |
| 3 | Real inference evidence | `weights_independently_verified=true` set by an operator after re-computing the artifact hash from the weight files; the verification report's `weights_evidence_tier` reads `independently-verified` | operator sign-off |
| 4 | Verified evaluation | Promotion decision recorded from a run bound to verified (non-synthetic) benchmark items; synthetic-only results never qualify | research registry |
| 5 | Payment settlement contract | Official Hubtel integration contract verified; sandbox credentials authorized by an operator; `LIGHTWORLD_HUBTEL_SANDBOX_ENABLED` remains false until then | operator sign-off |
| 6 | Email delivery verified | SMTP contract checked end-to-end; `LIGHTWORLD_EMAIL_DELIVERY_VERIFIED=true` (account recovery stays 503 without it outside dev) | operator sign-off |
| 7 | Backup rehearsed | A quiesced, verified v2 backup has been restored with `scripts/restore.sh` into an isolated scratch stack and independently verified | operator sign-off |
| 8 | Rollback rehearsed | Actual previous immutable API/web images and compatible schema verified by a rollback rehearsal (automatic command currently refused) | operator sign-off |
| 9 | Secrets managed | No secret in git; staging secrets come from the operator store into `deploy/.env.staging` (git-ignored) | repository audit |

---

## 2. Docker packaging

* `Dockerfile` — backend: multi-stage build, non-root `lightworld` user,
  `HEALTHCHECK` against the liveness probe, uvicorn factory start.
* `Dockerfile.frontend` — Next.js standalone build, non-root, health-checked.
* `.dockerignore` — keeps secrets, caches, datasets and DR artifacts out of
  build context.
* `docker-compose.yml` — staging rehearsal stack: PostgreSQL 17 (health
  gated), API, web. **This is rehearsal infrastructure, not production.**

Build and run:

```bash
cp deploy/.env.staging.example deploy/.env.staging   # then fill it
docker compose --env-file deploy/.env.staging build
scripts/deploy_staging.sh
```

---

## 3. Staging configuration

`deploy/.env.staging.example` is the authoritative checklist of every
environment variable the platform understands, grouped by subsystem with the
fail-closed default stated for each. Rules:

* `LIGHTWORLD_ENVIRONMENT=production` additionally enforces (in code):
  explicit non-dev JWT secret, non-SQLite database, verified SMTP when SMTP
  is configured.
* Every external integration (chat provider, embedding provider, local
  inference, Hubtel sandbox, SMTP) is opt-in via full configuration PLUS an
  explicit verification flag; anything partially configured is refused at
  startup rather than degraded silently.
* `deploy/.env.staging` is git-ignored; only the example template is
  committed.

---

## 4. Health checks

| Endpoint | Purpose | Consumer |
|----------|---------|----------|
| `GET /api/v1/health` | Cheap liveness (no dependencies touched) | Docker HEALTHCHECK, load balancers |
| `GET /api/v1/ready` | Per-subsystem readiness: database, chat provider, documents storage writability, malware scanner posture, email delivery posture, weights evidence tier | deployment gate (`scripts/deploy_staging.sh` step 4), `scripts/monitor.sh` |

Readiness semantics: `ready` requires the database; degraded subsystems are
reported per-check so operators see exactly which dependency is unhealthy.
The `weights_evidence` check surfaces the DIRECTIVE 006 Task 4 evidence tier
so an operator-attested serving can never masquerade as independently
verified in operations tooling.

---

## 5. Deployment procedure

`scripts/deploy_staging.sh` performs: build → PostgreSQL up + health wait →
API/web up → readiness gate (non-zero exit on failure). The script refuses
to run without `deploy/.env.staging`. Roll-forward re-runs the same script;
immutable release selection and rollback remain separate blocking tasks (below).

---

## 6. Backup and restore

Operator recovery uses explicit project/profile and environment-file
selection. See `deploy/beta/RUNBOOK.md` for the exact commands. The v2
backup format requires a new private directory, operator-attested
quiescence of all writers and a stopped API. The manifest is published
only after strict archive checks. The restore tool refuses untrusted
provenance and non-scratch projects; it creates a separate fresh
database, verifies restored document digests and does not serve traffic.
Old backup formats are not accepted automatically and must be preserved
for reviewed migration. The scripts do not authorize live data
replacement, cross-store snapshot claims or a production deployment.
**A backup that has never been restored is not a backup.**
Both hosted operator-tool rehearsal and host-specific recovery sign-off
are required. Preserve protected off-host backups.

---

## 7. Monitoring

`scripts/monitor.sh [base-url] [interval]` polls liveness and readiness and
alerts on stderr when readiness is degraded. It is the minimal local
monitoring loop; production monitoring (metrics scraping, alerting) is a
post-cutover concern and deliberately not wired to any paid service.

---

## 8. Rollback

Automatic rollback is fail-closed. The previous implementation did not
bind its inspected image tag to the actual Compose deployment.
A verified immutable API/web release pair, migration compatibility,
release manifest, backup and isolated rollback rehearsal are outstanding.
See the controlled-beta runbook and `docs/operations/IMMUTABLE_RELEASES.md`.
The staging identity planner is not a live rollback authorization.
No live rollback is authorized.

---

## 9. Rate limiting

Three layers, all fail-closed and documented:

1. **Global per-IP limiter** (`LIGHTWORLD_GLOBAL_RATE_LIMIT_PER_MINUTE`,
   default 600/min) — HTTP middleware; health/ready probes exempt so
   monitoring never self-throttles. Returns 429 with `Retry-After`.
2. **Chat limiter** (`LIGHTWORLD_CHAT_RATE_LIMIT_PER_MINUTE`, default
   20/min per user) — enforced before a message is metered.
3. **Auth abuse throttles** — login failures (per identity AND per IP) and
   recovery requests (per IP, every admitted request counts) with escalating
   lockouts and `Retry-After` (DIRECTIVE 006 Task 1).

All three are per-process sliding windows — the documented placeholder for a
durable shared quota service; horizontal scaling requires that upgrade and
it is tracked in docs/EXECUTION_BACKLOG.md.

---

## 10. Secure configuration management

* Secrets never live in the repository; the public-repo hygiene rules
  (no proprietary datasets, private weights, production credentials,
  customer records) are enforced by review and by the periodic
  credential-leak scan over the full history.
* Configuration is validated at startup (`Settings.validate_runtime`) with
  production-specific fail-closed rules; a misconfigured service refuses to
  start instead of starting half-secured.
* The audit trail records operator actions (billing transitions, training
  authorization, promotion decisions, document lifecycle) so every
  operational change is traceable.

---

## 11. Explicitly NOT done (honest gaps)

* No production deployment exists and none is authorized yet.
* No paid monitoring/alerting service is configured (no account, no
  credentials).
* The durable rate-limit store, metrics scraping and TLS termination are
  operator/deployment concerns tracked in the backlog — the code-level
  pieces here are the rehearsed minimum, not the final production shape.
