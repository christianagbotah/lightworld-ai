# Lumi VPS storage and immutable release policy

Effective 2026-12-03. Canonical source: christianagbotah/lightworld-ai.
Do not change repository visibility. GitHub-hosted CI is the authorized
build/test/research environment. Shared VPS serves verified runtime only.

## Scope and retention

Separate static preview and private-browser Alpha environments. Each
retains the current verified release and previous known-good release
(if one exists). Do not fabricate a previous release. Additional releases
are held only with explicit recovery, compatibility or investigation reason.
Future backend deployments also use the existing immutable-release and
operator-recovery protocols. No production API/database/model server
is currently deployed for Lumi. Do not treat static health as backend health.

Durable prerelease tags are lumi-alpha-<12-char commit> and
lumi-preview-<12-char commit>. Assets must include the exact verified
static runtime archive and SHA256 manifest; verify the full source commit
inside the archive, remote tag identity, downloaded bytes and safe paths.
No credentials, private held-out cases, weights, account data, or backups
in public releases. Expiring Actions artifacts are not durable recovery.
Existing historical verified releases are recorded in the repository's
GitHub Releases page.

## Mandatory deployment preflight and postflight

All Lumi deployment and cleanup operations must coordinate on the same
project-scoped flock (configured on the server). The installed root-only
lumi-storage-plan command supports --environment alpha|preview,
--check-remote, and --gate. The gate rejects inconsistent protected
identities, missing previous releases, wrong current pointers and extra
entries. Run it before and after any deployment outside the deployment
lock; acquire the same lock for the actual change and recheck identities.
Never start a second maintenance job while the lock is held.

The planner is deliberately read-only and reports holds rather than
deleting directories. The connected server tool refused the proposed
automatic destructive deployment/retention operation. Full unattended
post-deployment removal remains blocked pending an authorized,
tested implementation; an operator must use exact-path, verified
cleanup and pass the gate before marking deployment complete.
Do not bypass the lock or use broad rm, prune, or age-based deletion.

## Safe cleanup contract

Inventory exact resolved project paths, ownership, mount boundaries,
process references (cwd, executable, file descriptors, maps, argv),
service definitions, symlinks and Git state. Require durable recovery
before deleting a release. Re-download and compare archive bytes and
release tree; retain current and previous. Require tracked source and
all local refs/reflog objects recoverable before removing a clone.
Use git worktree remove for registered clean worktrees; never force
dirty removal. Generated dependencies/builds can be removed only after
successful hosted recovery and absence of live references. Hold any
uncertain or unique material. Keep sensitive path-level audits and
release records root-only, outside GitHub. No private model or research
checkpoint deletion. Shared logs and backups are outside routine
project cleanup; no shared log rotation or new competing timer.
Future build scratch must be hosted, or explicitly isolated, verified,
and removed after successful artifact preservation.

## Thresholds and monitoring

<65% healthy; 65–75% monitor; 75–85% warning; 85–90% mandatory
verified cleanup; >=90% critical. Use existing shared
lightworld-storage-watch; no additional global cron/timer. The
project gate reports matching disk utilization/status. Keep private
audit logs bounded by an approved evidence retention policy; compress
historical logs only after preserving required evidence. Never shorten
database backup retention to achieve disk targets.

## 2026-12-03 execution checkpoint

Published and byte-verified four durable static frontend prereleases
(current Alpha dbf26cd, previous 6da8107, retired 8916b40,
preview 33589ed). Immediate verified cleanup removed 18 scoped
directories, 1,045,413,888 allocated bytes. Two Alpha releases and one
preview release remain. Unique local commits and dirty worktrees held.
Private reviewed recovery bundle checksum passed. Origin preview HTTP
200, Alpha anonymous 401, backend route 404 as designed; Nginx config
validated. Full backend, database, workers, authenticated browser
generation and backup restoration are not claimed from static probes.
No new inference or application build ran on VPS. Remaining follow-up:
durable private checkpoint retention, approved automated post-deployment
deletion, separate deployment recovery rehearsal and exact private
cleanup report. See EXECUTION_BACKLOG.md.
