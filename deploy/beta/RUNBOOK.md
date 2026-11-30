# Controlled-beta runbook (DIRECTIVE 011 Task 6)

Operator procedures for the isolated beta environment. Everything here
extends the existing tooling (`scripts/backup.sh`, `scripts/monitor.sh`,
`scripts/resource_sizing.py`) — nothing in this runbook invents new
mechanisms.

## 0. Prerequisites (every one blocking)

1. TLS certificates provisioned at `/etc/lightworld/beta/tls/`
   (fullchain.pem + privkey.pem, operator-owned).
2. Env file at `/etc/lightworld/beta/beta.env` with: LIGHTWORLD_
   PG_PASSWORD, LIGHTWORLD_JWT_SECRET, LIGHTWORLD_CORS_ORIGINS (the
   beta URL), LIGHTWORLD_PG_PASSWORD for the beta database. NEVER
   committed.
3. `deploy/beta/RESOURCE_BUDGETS.md` gate satisfied: a signed
   CAPACITY_REVIEW.md with measured host numbers exists HERE.
4. A restore rehearsal passed on this host (the staging rehearsal's
   restore check is the template).
5. Model artifact provisioned via `scripts/provision_model_artifact.py`
   with its sha256 recorded; serving profile chosen from measured
   numbers (DIRECTIVE 011 Task 2 evidence).

## 1. Deploy (first or updated release)

```bash
# from a verified checkout at the release tag/commit
docker compose -f docker-compose.yml -f deploy/beta/docker-compose.beta.yml \
    --env-file /etc/lightworld/beta/beta.env up -d --build
# verify health through the PROXY (TLS), not direct ports
curl -fsS https://<beta-host>/api/v1/healthz
# verify unauthenticated traffic to the API directly is refused:
#   beta publishes ONLY 80/443 through nginx
```

Record the deployed image digests and the git commit in the beta log.

## 2. Backups (before every rollout + nightly)

```bash
scripts/backup.sh            # existing tool: dumps + sha256 manifest
sha256sum -c <manifest>      # manifest verification must PASS
```

Restore rehearsal (quarterly minimum): restore into a scratch database
from the newest verified manifest and run the smoke suite against it.

## 3. Monitoring

```bash
scripts/monitor.sh           # existing tool: health + resource posture
```

Watch: API health, pg health, document store growth, chat rate-limit
rejections (proxy + app), and model-serving latency percentiles. Alert
thresholds live with the beta operator, not in this repository.

## 4. Rollback (the only reason we keep the previous release)

```bash
# 1. stop traffic
docker compose -f docker-compose.yml -f deploy/beta/docker-compose.beta.yml \
    --env-file /etc/lightworld/beta/beta.env stop api web
# 2. restore the last verified database backup if the release changed
#    schema or data semantics (migrations run forward-only; a rollback
#    that crosses a migration needs the restore, never a downgrade)
scripts/restore.sh <manifest>   # when schema/data changed
# 3. deploy the PREVIOUS verified release (tag/commit + image digests
#    recorded in the beta log at its rollout)
git -C <checkout> checkout <previous-release-ref>
docker compose -f docker-compose.yml -f deploy/beta/docker-compose.beta.yml \
    --env-file /etc/lightworld/beta/beta.env up -d --build api web
# 4. verify health + one real chat turn + one document upload end-to-end
```

## 5. Incident handling

* Security incidents: capture timestamps, freeze writes to the audit
  log, preserve the affected volumes, then rotate credentials.
* Data incidents: identify affected tenants from `AuditEventModel`,
  notify per the beta terms (`docs/BETA_TERMS.md`).
* Model misbehavior: the feedback/incident pipeline (DIRECTIVE 010
  Task 6) is the intake; qualification review (DIRECTIVE 011 Task 5
  protocol) decides serving changes — never ad-hoc model swaps.

## 6. What this beta must NEVER do

* No live payments (sandbox only; Hubtel production gates stay closed).
* No confidential evaluation content in logs, feedback text dumps, or
  public surfaces.
* No deployment on the shared VPS without the signed capacity review.
