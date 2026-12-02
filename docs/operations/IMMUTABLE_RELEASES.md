# Immutable release identities and two-release policy

Status: staged implementation and hosted rehearsal candidate. Not a live
release manager or deployment authorization.

## Release identity

A release record binds a full source commit, exact local API and web
image IDs, one migration revision, and a nonsecret configuration
contract digest. The release ID is the SHA-256 of the canonical record.
Record creation inspects both images and requires their revision labels
to match the declared commit. A label is not independently signed build
provenance; the operator must still verify the build and release evidence.
The record is exclusively created and revalidated when read.

The current implementation supports staging only. The public configuration
contract digest is supplied by the operator; the rehearsal uses the base
Compose file hash and holds the environment and public frontend origin
fixed. It does not authenticate secret configuration or establish
compatibility for arbitrary deployments.

Use the CLI only on a reviewed isolated host with prebuilt images:

    python3 scripts/release_ops.py record --help
    python3 scripts/release_ops.py overlay --help
    python3 scripts/release_ops.py switch-plan --help
    python3 scripts/release_ops.py retention-plan --help

The generated overlay selects exact content IDs, resets build instructions
and forbids registry pulling. The switch plan refuses different migration
revisions or configuration contract digests. Equality is necessary but
not sufficient to prove application/data compatibility. There is no
automatic live switch or migration downgrade.

## Rehearsal

The hosted immutable-release workflow builds two distinct pairs of actual
API and web images from the SAME source commit with separate rehearsal
labels. It checks the exact running container image identities, performs
a previous -> current -> previous switch, checks application health and
the migration revision, and checks that persistent database and document
fixtures survive the switch. It also runs the retention planner.

This tests image-pair selection and same-schema rollback mechanics, not
compatibility between different historical source releases. True
cross-release rollback, app-level acceptance, trusted release provenance
and host-specific approval remain required.

## Two-release retention

For each independently deployed service, keep the active verified release
and one explicitly selected verified rollback release. The staging
application consists of a coupled API/web pair, so both image IDs are
retained together. The policy planner uses operator-supplied release
records and scans ALL local Docker containers, including stopped
containers and other Compose projects. Shared or referenced images are
blocked from even being manual review candidates.

The planner does not prove that operator-designated active/previous
records passed acceptance, nor can it see all external service units,
schedulers, bind mounts, directories or off-host references. An operator
must reconcile those separately, confirm recoverability and review exact
candidate ownership. No deletion command, automatic pruning, database
replacement or volume removal is included. Do not use Docker-wide prune
as a retention policy.

The next implementation step is a signed or independently verified
release promotion record, actual previous-source rehearsal, and a
transactional release pointer with explicit approved cleanup candidates.
Only then may deployment-time retention enforcement be considered.

## Blocking gates

- Hosted image-pair drill must pass before claiming even same-source
  rollback mechanics work.
- Release build provenance and independently verified deployment records.
- Actual previous-source/schema compatibility and restoration plan.
- Operator-authorized host/capacity, maintenance and rollback review.
- Model intelligence qualification and production acceptance.
