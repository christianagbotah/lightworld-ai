# P0 foundation + end-to-end grounded chat vertical slice (post-review corrections)

Branch: `feat/p0-foundation-grounded-chat` (based on canonical `origin/main`).
Stacked research branch: `feat/p1-research-foundation` (rebased on the
corrected P0 branch).

## Response to the independent engineering review (DIRECTIVE 003)

Every requested correction is implemented, tested and verified below. Merge
approval was withheld pending these; they are now ready for re-review.

### P0-A — critical security corrections (all 8 items)

| Requested correction | Implementation | Test evidence |
|---|---|---|
| Separate platform admins from tenant owners and ordinary users | `src/lightworld_ai/roles.py`: three-tier hierarchy (member / owner+admin = tenant-scope / platform_admin) used by every guard | tests/test_security_isolation.py |
| Public registration must never grant platform administration | registration creates exactly one tenant-scope owner; `assert_assignable_role` guards the invariant; role is read from the DB row, never from JWT claims | TestRegistrationNeverGrantsPlatformPrivileges, TestForgedTokenCannotEscalate |
| Explicit platform administrator provisioning | audited `POST /admin/platform/provision` (requires an existing platform admin) + out-of-band bootstrap `scripts/provision_platform_admin.py`; every grant/revoke audit-logged | TestPlatformAdminProvisioning (grant, revoke, 401/403/404 cases) |
| Restrict global source approval, research management and global audit to authorized platform personnel | `require_platform_admin` on all global admin/research routes | TestAdminAuthorizationBoundaries, TestResearchRequiresPlatformAdmin |
| Restrict tenant administrators to their own tenant records | `/admin/tenant/users` + `/admin/tenant/audit`, every query filtered on the principal's tenant_id | test_tenant_admin_sees_only_own_tenant |
| Derive reviewer identity from the authenticated principal | reviewer field REMOVED from all request schemas; stored reviewer is always the principal's email | test_reviewer_identity_derived_from_principal, TestReviewerIdentityFromPrincipal |
| Negative security tests with multiple tenants and unauthorized users | 30+ adversarial tests: cross-tenant read/chat/delete, forged role and tenant claims, provisioning abuse, unknown-role fail-closed | tests/test_security_isolation.py |
| Apply corrections to both P0 and P1 branches | P1 branch rebased onto corrected P0; P1 routes use the same guards | both branches share deps.py/roles.py |

### P0-B — streaming chat reliability (all 5 items)

| Requested correction | Implementation | Test evidence |
|---|---|---|
| Commit the assistant response before the done event | persist-then-emit ordering; persistence failure => generic error event, NO done event, no assistant row | test_persistence_failure_yields_error_and_no_done |
| Rollback, cancellation and interrupted-stream handling | `GuardedStreamingResponse` closes the SSE generator deterministically on disconnect; interrupted marker message (interrupted=True, grounded=False) + `chat.interrupted` audit event via a dedicated engine; no done frame ever emitted for an interrupted stream | test_interrupted_stream_persists_marker_and_audits |
| Prevent internal exception details from reaching users | generic error events only; full details logged server-side with request ids | test_provider_exception_yields_generic_error_only |
| Latest conversation messages, not the oldest 20 | `order_by(created_at.desc()).limit(20)` then chronological restore | test_provider_receives_latest_twenty_in_order |
| Regression tests for persistence failure, disconnects, concurrency and tenant isolation | all present and green | tests/test_chat_reliability.py (7 tests) |

### P0-C — grounding and citation integrity (all 7 items)

| Requested correction | Implementation | Test evidence |
|---|---|---|
| Never grounded merely because retrieved context exists | final grounded verdict computed by `citation_guard.py` from verbatim evidence support; provider self-reported flag can only downgrade | test_context_presence_alone_is_not_grounding |
| Validate citation identifiers against approved retrieved passages | source_id + metadata + excerpt provenance checks; violations drop citations | tests/test_citation_integrity.py |
| Evidence-support checks and appropriate abstention | residual-sentence support check (platform framing stripped first); unsupported content voids grounding; clean abstention preserved | test_provider_reported_grounded_cannot_upgrade |
| Prevent unapproved or fabricated source citations | citation frames buffered until validation; only guard-validated citations ever emitted to ANY SSE frame | test_fabricated_citation_reaches_client_dropped |
| Clearly identify synthetic data, including through external providers | mandatory synthetic caution sentence for every provider; external provider no longer self-declares grounded | TestGuardSyntheticLabelling |
| Prompt-injection resistance tests | injected-citation, instruction-payload and label-stripping attacks all fail closed | TestPromptInjectionResistance |
| Keep external inference disabled until independently verified | `external_inference_verified` flag, fail-closed in config + provider builder | TestExternalProviderGate |

### P1-A — research integrity (all 8 items)

Evaluation runs bind to the exact model identifier, immutable artifact hash,
model version, dataset id/version/hash, benchmark version and execution
configuration; cross-model and stale-artifact promotions are refused;
research-stage approval is separate from production promotion; synthetic
benchmark results alone can never qualify a model for commercial
deployment; accepted AND rejected decisions persist; model and dataset
lifecycle auditing is live; comprehensive negative/regression tests in
tests/test_research_integrity.py (16 tests).

### P1-B — LumiBench-GH

`src/lightworld_ai/research/lumibench/`: all 19 required domains, modular
item spec with source provenance, reviewer identity, versioning, difficulty,
scoring criteria and permitted usage; synthetic tests strictly separated
from verified benchmark questions (verified registration is honestly
refused until a verified source is approved); benchmark runs reuse the P1-A
binding machinery. **No authoritative answers are fabricated and no
Ghanaian expert validation is claimed** (docs/LUMIBENCH.md).

### P1-C — model training infrastructure

`src/lightworld_ai/research/training/`: open-weight model registration with
licensing records (registry), dataset validation and preparation, tokenization
configuration, LoRA/QLoRA configuration, training plan manifests with
deterministic hashes, GPU memory estimation (labelled estimates), checkpoint
management, evaluation comparison, honest model cards, quantization and
inference export. **Not activated: no GPU usage, no training performed, no
claims otherwise** (docs/TRAINING_INFRASTRUCTURE.md).

## CI limitation (honest statement)

GitHub Actions is blocked by an account budget restriction; the jobs have
NOT executed and no minutes were purchased. `scripts/verify_all.sh` provides
reproducible, independently executable verification covering backend tests,
real-PostgreSQL integration (incl. Alembic up/down over the full
0001->0005 chain), frontend typecheck/lint (and opt-in production build),
dependency audits and the security regression suites.

## Verification evidence (executed 2026-11-29, locally)

- pytest: **173 tests passing** (169 unit/API/security/reliability/research/lumibench/training + 4 real-PostgreSQL integration)
- PostgreSQL integration: 4/4 green (migrations reversible, raw-SQL tenancy)
- frontend: `tsc --noEmit` clean, eslint clean, `next build` succeeds
- `pip-audit --strict -r requirements.txt`: no known vulnerabilities
- ruff clean; mypy clean (50 files)

## Honesty statements

- No model has been trained; no GPU or paid service was used.
- No real Ghanaian data has been ingested; every corpus artifact is a
  labelled synthetic fixture.
- External inference is disabled pending independent verification.
- No deployment; no credentials in Git; GitHub CI not executed.

## How to verify locally

```sh
pip install -r requirements.txt
bash scripts/verify_all.sh          # all gates, no GitHub minutes
VERIFY_BUILD=1 bash scripts/verify_all.sh   # includes the frontend build
```
