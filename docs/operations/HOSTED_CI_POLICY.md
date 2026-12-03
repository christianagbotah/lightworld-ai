# Lightworld AI CI/CD policy — 2026-12-03

Owner direction: use GitHub-hosted Actions instead of resource-constrained
Lightworld Central CI. The canonical christianagbotah/lightworld-ai
repository is public and Actions is enabled (verified 2026-12-03).
Existing Foundation jobs run on ubuntu-24.04 GitHub-hosted runners.
Do not dispatch self-hosted or Central CI jobs as a fallback.
Use standard free public-repository runners; no paid larger runners or
new subscriptions without owner approval.

Build, lint, typecheck, test, staging rehearsals and bounded CPU research
run on hosted runners. The shared VPS is for verified runtime artifacts
only, subject to capacity and deployment checks. Preserve source identity,
checksums, rollback and evidence. Never publish credentials, customer
records, confidential evaluation items or private model checkpoints in
public source, logs, caches, releases or workflow artifacts. Use minimum
workflow permissions and isolated fixtures. Hosted workflow success
does not establish model qualification or production readiness.

2026-12-03 baseline: Native 001 run 47009265974 and Foundation runs
47009265853/47009271529 succeeded. Native 001 accuracy gate failed.
