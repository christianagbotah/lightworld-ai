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
   beta URL), LIGHTWORLD_BETA_PUBLIC_ORIGIN (exact HTTPS origin), and a
   separate beta database password. NEVER
   committed.
3. `deploy/beta/RESOURCE_BUDGETS.md` gate satisfied: a signed
   CAPACITY_REVIEW.md with measured host numbers exists HERE.
4. A restore rehearsal passed on this host (the staging rehearsal's
   restore check is the template).
5. Admission enforcement: IMPLEMENTED (DIRECTIVE 011 Task 5) - the
   overlay sets `LIGHTWORLD_BETA_ACCESS_ENFORCEMENT=enforced`, so every
   authenticated `/api/v1` request requires an ACTIVE beta participation
   and registration is invitation-only. Still blocking: the reviewed
   model-powered runtime configuration (serving profile chosen from
   measured numbers).
6. Model artifact provisioned via `scripts/provision_model_artifact.py`
   with its sha256 recorded; serving profile chosen from measured
   numbers (DIRECTIVE 011 Task 2 evidence).

## 1. Deploy (first or updated release)

```bash
# from a verified checkout at the release tag/commit
# use an explicit distinct Compose project for all beta operations
# verify/backup the database first; this is NOT a production release command
docker compose -p lightworld-beta -f docker-compose.yml -f deploy/beta/docker-compose.beta.yml \
    --env-file /etc/lightworld/beta/beta.env config --quiet
docker compose -p lightworld-beta -f docker-compose.yml -f deploy/beta/docker-compose.beta.yml \
    --env-file /etc/lightworld/beta/beta.env up -d postgres
docker compose -p lightworld-beta -f docker-compose.yml -f deploy/beta/docker-compose.beta.yml \
    --env-file /etc/lightworld/beta/beta.env run --rm api alembic upgrade head
docker compose -p lightworld-beta -f docker-compose.yml -f deploy/beta/docker-compose.beta.yml \
    --env-file /etc/lightworld/beta/beta.env up -d --build
# verify health through the PROXY (TLS), not direct ports
curl -fsS https://<beta-host>/api/v1/health
# verify unauthenticated traffic to the API directly is refused:
#   beta publishes ONLY 80/443 through nginx
```

Record the deployed image digests and the git commit in the beta log.

## 2. Backups (before rollout and scheduled maintenance)

The operator must establish a maintenance window and quiesce ALL writers
(including API, external workers and any direct database/document writes).
The backup tool refuses a running API. It does not stop services itself,
and the operator's quiescence attestation is not a distributed snapshot.
Choose a new private backup directory outside the repository and any
public web root. Prebuild the verified API image before backup.

```bash
scripts/backup.sh /secure/backups/lumi-beta-unique-id \
    --project lightworld-beta --profile beta \
    --env-file /etc/lightworld/beta/beta.env --writers-quiesced
python3 scripts/recovery_ops.py verify /secure/backups/lumi-beta-unique-id
```

The v2 backup format includes one gzip layer per archive, strict checksums,
operator-attested quiescence metadata and verified document paths. The
final checksum manifest is created only after verification. Copy the
backup to protected off-host storage. Do not use an untrusted SQL dump;
checksums detect corruption, not source authenticity. Keep older backup
formats intact pending reviewed migration.

Restore rehearsal: use an isolated Docker host and a newly named
`lightworld-restore-<unique-id>` Compose project, a dedicated staging
environment file and the exact local API image ID recorded in the backup, tagged for the scratch project. A rebuilt or different image is refused.
The scratch tool refuses pre-existing containers, networks or volumes.
It restores into a fresh database without dropping the source database,
re-exports document content for digest comparison and does not start
API/web traffic. Serialize operations; do not reuse scratch project names.
The operator must separately verify application-level consistency and
readiness before any cutover.

```bash
scripts/restore.sh /secure/backups/lumi-beta-unique-id \
    --project lightworld-restore-unique-id --profile staging \
    --env-file /secure/scratch.env \
    --confirm-project lightworld-restore-unique-id --trusted-backup
```

Live replacement of the beta database is deliberately unsupported by this
script. Any live cutover, restoration or removal of scratch data needs a
separate reviewed maintenance plan and explicit authorization.

## 3. Monitoring

```bash
scripts/monitor.sh           # existing tool: health + resource posture
```

Watch: API health, pg health, document store growth, chat rate-limit
rejections (proxy + app), and model-serving latency percentiles. Alert
thresholds live with the beta operator, not in this repository.

## 4. Rollback (retain only one verified previous release)

Automatic rollback is currently refused by `scripts/rollback.sh` because
the old command checked a tag but did not actually select it in Compose.
Before activating rollback, the release process must bind immutable API
and web image digests, the migration identity, configuration compatibility,
and the last verified backup to a release record. Exercise a rollback to
the actual previous release in an isolated environment before cutover.
Do not assume that checking out an old source commit or restarting Compose
selects a compatible image. Do not use the scratch restore tool to replace
a live database.

When a release fails, freeze traffic under an approved maintenance plan,
preserve current state, and review the prior release and schema
compatibility. If migration semantics changed, restore into a separate
verified scratch stack and validate its data before a separately authorized
cutover. Retain the active verified release plus one verified rollback
release; no deletion of other services or data is authorized here.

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
