# Execution checkpoint

Bootstrap: 2026-11-28. Project working title Lightworld AI; candidate model family Lumi. Names not cleared. No dataset, trained weights, inference provider, budget, or deployment authorized yet.

Implemented: repository foundation, architecture, prioritized backlog, implementation handoff and a fail-closed source permission contract. Evidence: dependency-free unit tests in tests/; CI workflow in .github/workflows/ci.yml.

Next: P0 reproducible full-stack setup and P1/P3 synthetic grounded chat vertical slice; then approved-source ingestion and model benchmark. Z.ai has not been invoked from this environment.

## 2026-11-29 - P0 foundation + grounded chat vertical slice (branch feat/p0-foundation-grounded-chat)

Context: the previously reported "116 files / four commits" were **not
present in any reachable environment** (GitHub holds only main; no local
feature branch existed). The implementation was therefore rebuilt from the
canonical main. What follows is the actual, verifiable state of this branch.

Implemented and verified on this branch:

1. Monorepo: FastAPI authoritative backend (ADR 0001), Next.js 15 frontend
   in `frontend/` (pure API client), Alembic migrations, pinned deps.
2. Auth (JWT/argon2id), tenant isolation, sessions CRUD, SSE streaming
   grounded chat with persisted citations, admin source approval workflow
   running through the canonical fail-closed `SourceApproval` contract,
   audit trail, per-user chat rate limit (in-memory placeholder).
3. Provider-independent gateway; deterministic offline provider default;
   optional external provider opt-in only; zero vendor SDKs (ADR 0002).
4. Hybrid retrieval (lexical + hashing-vector) over permission-checked
   synthetic fixtures only; fixtures labelled per docs/SYNTHETIC_FIXTURES.md.
5. Quality gates (executed, output captured):
   - canonical unittest: 4 tests OK
   - pytest: **55 passed** (incl. 4 real-PostgreSQL integration tests via
     embedded PostgreSQL 16 / pgserver; CI uses a postgres service)
   - ruff: clean; mypy: clean (25 files)
   - frontend: `tsc --noEmit` clean, eslint clean
   - `pip-audit -r requirements.txt`: **no known vulnerabilities**
     (initial pins had 30 advisories in pyjwt/pydantic-settings/starlette;
     pins upgraded to patched versions and re-verified)
6. Threat model v1 and dependency/license audit recorded in docs/.

Honest limits: no model trained; no verified Ghanaian data ingested (all
corpus content is labelled synthetic fixtures); no deployment; external
inference disabled; in-memory limiter is a P0 placeholder.

Next: P1-002 dataset registry hardening (versioning/provenance/integrity),
P1-004 hybrid retrieval upgrade path (real embeddings + pgvector), P1-005
Ghana evaluation harness, model/experiment manifests and promotion gates,
then approved-source ingestion after P1-001 verification.

## 2026-11-29 (later) - P1 research foundation (stacked branch feat/p1-research-foundation)

Implemented and verified on this stacked branch:

1. P1-002 dataset registry: versioned, content-addressed manifests (per-item
   sha256 + artifact hash), provenance metadata, integrity verification API;
   fail-closed TRAINING permission through the canonical SourceApproval
   (synthetic fixtures can never become training data).
2. P1-005 evaluation harness `ghana-synthetic-v1`: 8 pinned cases measuring
   grounded_accuracy / citation_accuracy / abstention_accuracy / determinism;
   results persisted (eval_runs) with per-case detail.
3. Model registry with weights-source provenance; refuses unevidenced
   "lightworld-trained" claims (no model has been trained).
4. Experiment manifests pinning dataset id+version, model, config and seed
   (reproducibility contract; nothing is executed).
5. Promotion gates: predefined thresholds, fail-closed evaluation, persisted
   decisions with machine-readable reasons; promote-only-when-all-green.
6. Migration 0002_research (reversible); admin research API endpoints.

Evidence: 68 tests passing (13 new research tests), mypy clean (30 files),
ruff clean, canonical unittest OK. Honest limits: benchmark measures
pipeline behaviour on synthetic fixtures only; no verified Ghanaian data; no
training performed; no GPU/paid services touched.

## 2026-11-29 (DIRECTIVE 003) - review corrections, LumiBench-GH, training infrastructure

ChatGPT's independent engineering review (PR #2) withheld merge approval
pending P0-A/P0-B/P0-C corrections. All corrections were implemented on the
P0 branch, the P1 branch was rebased onto the corrected P0, and the research
foundation was extended with P1-A research integrity, P1-B LumiBench-GH and
P1-C training infrastructure.

P0-A (security corrections; commit "fix(security,chat): P0-A/P0-B/P0-C
corrections from independent review"):
- three-tier role hierarchy (member / tenant owner-admin / platform_admin),
  strictly separated; public registration creates exactly one tenant owner
  and can never grant platform administration (assert_assignable_role guard)
- explicit platform-admin provisioning: audited endpoint requiring an
  existing platform admin + scripts/provision_platform_admin.py out-of-band
  bootstrap; roles are read from the database user row, never from JWT claims
- global knowledge-source approval, research management and the global audit
  trail are platform-admin only; tenant admins reach their OWN tenant
  records only (/admin/tenant/users, /admin/tenant/audit)
- reviewer identity always derived from the authenticated principal; the
  reviewer field was removed from every request schema
- 30+ negative security tests: multi-tenant isolation, forged-token role and
  tenant escalation, provisioning abuse, body-identity injection attempts

P0-B (streaming reliability): the assistant message is committed BEFORE the
done event (persistence failure -> generic error event, no done, no row);
GuardedStreamingResponse closes the SSE generator deterministically on
client disconnect, records an interrupted marker message (interrupted=True,
grounded=False) and a chat.interrupted audit event; no internal exception
details reach clients; history now uses the LATEST 20 messages; regression
tests cover persistence failure, provider contract violations, disconnect,
parallel streams within/across tenants and the history window.

P0-C (grounding/citation integrity): citation_guard.py computes the final
grounded verdict from verbatim evidence support, never from context
presence; citation identifiers are validated against approved retrieved
passages (metadata + excerpt provenance); citation frames are buffered and
only guard-validated citations are emitted; synthetic material carries the
mandatory caution sentence for every provider; external inference is
disabled until independently verified (external_inference_verified flag,
fail-closed in config and provider registry); prompt-injection resistance
tested (injected citations, instruction payloads, label stripping).

P1-A (research integrity): evaluation runs bind to the exact model id +
immutable artifact hash + version, dataset id/version/hash, benchmark
version and execution config; cross-model promotion and stale-artifact
promotion are refused; research-stage approval is separate from production
promotion and synthetic-only evidence can NEVER qualify a model for
production; both accepted and rejected decisions persist; model/dataset
lifecycle auditing; experiments verify dataset existence, exact version and
permitted usage.

P1-B (LumiBench-GH): modular 19-domain Ghana benchmark with versioned,
provenance-tracked, difficulty-graded items, an explicit review workflow
(reviewer identity from the principal), deterministic scoring and per-domain
metrics aggregated separately for synthetic vs verified items; verified
item registration is honestly refused until a verified source exists; no
authoritative answers fabricated and no Ghanaian expert validation claimed.

P1-C (training infrastructure): reproducible training plans (LoRA/QLoRA
configs, hyperparameters, tokenization, manifest hashes), formula-based GPU
memory estimates (labelled as estimates), content-addressed checkpoint
manifests with retention policy, honest model cards, quantization/inference
export configs and a validation CLI. NOT ACTIVATED: no GPU touched, no
training performed, no claims otherwise.

Quality gates actually executed for this checkpoint (scripts/verify_all.sh,
no GitHub Actions minutes used - CI remains blocked by the account budget
restriction):
- pytest (all suites): **173 passed** (169 unit/API/security/reliability/
  research/lumibench/training tests + 4 real-PostgreSQL integration tests)
- real-PostgreSQL integration incl. Alembic up/down reversibility over the
  full 0001->0005 migration chain: PASS
- frontend: tsc --noEmit clean, eslint clean, production build (next build)
  SUCCEEDS (routes prerendered)
- pip-audit --strict -r requirements.txt: no known vulnerabilities
- ruff: clean; mypy: clean (50 source files)

Honest limits: still no verified Ghanaian data ingested; every corpus
artifact remains a labelled synthetic fixture; no model trained; no GPU or
paid service touched; external inference disabled pending independent
verification.

Push status (updated 2026-11-29): the owner provided a GitHub access token,
so the sandbox is no longer credential-less. Executed and verified with
`git ls-remote`:

- `feat/p0-foundation-grounded-chat` pushed 06154a9 -> 88969f1
  (fast-forward); PR #2 head is now the corrected tip.
- `feat/p1-research-foundation` pushed 7df46ef -> 1cc6463 with
  `--force-with-lease` (the reconciled rebase onto the corrected P0; the
  pre-rebase tip 7df46ef was the expected remote state, so nothing
  unexpected was overwritten).
- PR #2 description replaced with the post-corrections evidence tables
  plus a timeline comment: https://github.com/christianagbotah/lightworld-ai/pull/2#issuecomment-7249278860
- Research PR #4 opened separately (stacked, targeting the corrected P0
  branch): https://github.com/christianagbotah/lightworld-ai/pull/4

Remote heads after push (verified via ls-remote): main b94cf3b,
feat/p0-foundation-grounded-chat 88969f1,
feat/p1-research-foundation 1cc6463, research/lumi-lab-v1 cdbe342.
Branch protection, visibility and CI settings were not changed; no GitHub
Actions minutes were purchased (the budget restriction stands).

Standing owner instruction now in force: every completed increment is
committed and pushed to GitHub immediately. The Git bundle and source
archives under the download directory remain as redundancy.

## 2026-11-29 - DIRECTIVE 004 (independent-review corrections, second round)

The reviewer verified the DIRECTIVE 003 corrections on GitHub and provided
four new blocking findings (PR #2 comment at 88969f1, PR #4 comment at
889ea84). All are implemented, tested and pushed.

### Implemented and verified (both branches; ADR 0003)

1. **Runtime-attested evaluation binding (004-A)**:
   `ChatProvider.attestation()` -> `RuntimeAttestation` (identity,
   implementation sha256, kind, version, tokenizer). Evaluation binds ONLY
   to the attested identity: the model record must declare the same
   `runtime_identity` and carry the same artifact hash, verified BEFORE any
   benchmark case executes (`research/binding.py`, coded `BindingError`s:
   unrelated weights, spoofed identity, retired model, non-live dataset,
   malformed hash, mismatched experiment, scope mismatch). Benchmark content
   hashes + scopes recorded on every run. A deterministic run can now
   structurally never be attributed to unrelated registered weights.
2. **Fail-closed streaming answer integrity (004-C)**: deltas are explicit
   `provisional: true`; the guard validates the full terminal content
   (evidence support, citations, bounded output) plus delta/terminal
   consistency BEFORE finalization; rejected drafts are replaced with a
   server-generated withheld-answer notice (+ synthetic caution), withdrawn
   via the `replaced` frame, never persisted as factual, audited as
   `chat.answer_replaced`; clean abstentions preserved; malicious-provider
   end-to-end test green.
3. **Disconnect-after-commit fix (004-D)**: completion flag set immediately
   after the DB commit, before the first post-commit yield - no duplicate
   interrupted marker; real-PostgreSQL cancellation/concurrency/persistence
   regressions (5 new integration tests, raw-SQL assertions).
4. **Production qualification (004-B)**: `production_promotion_enabled`
   flag (default false, fail-closed); verified-only scope + verified
   dataset + verified-subset typed metrics required; dataset
   version/hash/status/rights re-checked at decision time; invalid attempts
   never mutate a legitimate model's status; verified dataset eligibility
   derived from approved non-synthetic sources; dataset versions
   immutable; typed nested-metrics gate schema (no float(dict) casts).
5. **Strict release verification (004-E)**: `VERIFY_STRICT=1` -
   skipped mandatory gates are failures; genuine browser-to-FastAPI E2E
   (real uvicorn subprocess + real Chromium, 3 tests); frontend
   dependency audit added (found and fixed 2 HIGH PostCSS advisories via
   `postcss@8.5.34` resolution).
6. **Research consolidation (004-F)**: the independent research line
   preserved verbatim (`research/lumi_lab/v1/`, its 29 tool tests still
   pass); verified results ingest into the CENTRAL registry through a
   hash-chain-verified contribution gate; the smoke result is recorded as
   the NEGATIVE held-out result it is (0/20); externally executed runs can
   never promote any model.

### Branch state (pushed and verified with ls-remote)

- `feat/p0-foundation-grounded-chat` 320a600 (P0 + chat-integrity fixes,
  cherry-picked so PR #2 carries them): 103 backend tests green.
- `feat/p1-research-foundation` d7546a4 (rebased onto 320a600; the
  duplicated patch was dropped by the rebase): 208 backend tests, 9/9
  real-PostgreSQL integration tests, 3/3 genuine browser E2E tests,
  `VERIFY_STRICT=1 scripts/verify_all.sh` -> 11 gates PASS / 0 FAIL / 0
  SKIP (backend-tests, postgres-integration, frontend-typecheck,
  frontend-lint, frontend-build, backend-dependency-audit,
  frontend-dependency-audit, security-regressions, browser-e2e, ruff,
  mypy).
- PR #2 (chat pipeline corrections) and PR #4 (research stack) updated;
  PR #3 remains the untouched original independent research line.

### Honest limits (unchanged)

No verified Ghanaian data ingested; every corpus artifact remains a
labelled synthetic fixture; no model trained (the ingested smoke result is
an 18,125-parameter negative held-out experiment, not a capability claim);
no GPU or paid service touched; external inference remains disabled;
production promotion remains flag-disabled; no deployment. GitHub Actions
not executed (budget); no CI minutes purchased.

---

## 2026-11-29 (DIRECTIVE 005) — CI live, application integrity, knowledge engine, local inference, commercial stack

### Repository & CI (Task 1)

- Repository is PUBLIC with GitHub Actions operational. ChatGPT's commits
  preserved by fast-forward (no overwrite, no force): `8ac7f80` (P0 CI/async
  dependency fixes) and `da1a001` (benchmark fingerprint binding) now in the
  P1 branch history.
- Every genuine CI failure resolved: 9 ruff errors in ChatGPT's new files
  fixed (formatting-only; migration semantics unchanged), then the runner
  image failure diagnosed from real logs ("Playwright does not support
  chromium on ubuntu26.04-x64") and both jobs pinned to `ubuntu-24.04`.
- **CI verified GREEN on d9a83fe and a8d9c9f** with the full gate chain:
  ruff, mypy, 235+ SQLite tests, 9 real-PostgreSQL integration tests
  (alembic 0001..0006 up/down), 8 browser tests (3 API-level +
  **5 rendered Next.js UI**), Lumi Lab research tests, pip-audit strict,
  frontend tsc/eslint/audit/build. No success claimed for skipped tests.

### Application integrity (Task 2) — commit 604f97f

- Output limits enforced DURING generation: the provider loop stops the
  moment the next delta would cross the 6000-char cap; the draft is
  withdrawn (`replaced` frame, code=output_limit_exceeded), audited
  (`chat.output_limit_enforced`), never finalized, never persisted.
- Provisional answers are VISIBLY unverified drafts in the UI; interrupted
  partials render as unverified with citations suppressed.
- Real product bug fixed: the workspace never made the lazily-created
  session active, so the just-validated answer was wiped from the
  transcript after the first message of a new conversation.
- Session reload now restores provider/grounded metadata from the persisted
  state; persisted interrupted markers render with the unverified treatment.
- Genuine rendered Next.js E2E suite (5 tests) drives the production bundle
  in real Chromium: registration, onboarding, login error + success,
  streaming with the unverified badge, validated grounded answer, citations,
  reload via sidebar, Stop-interruption leaving an explicitly unverified
  partial.

### Ghana knowledge engine (Task 3) — commit a8d9c9f

- Candidate source registry documented (GSS, BoG, GRA, MoF, GHS, Parliament,
  GES, NaCCA, MoFA, GPHA, GhanaNLP) with URLs verified against public web
  results on 2026-11-29; nothing ingested or approved; exclusions explicit.
- Ingestion pipeline live: parse (text/markdown/html), deterministic
  chunking, duplicate detection (exact sha256 + 5-gram shingle Jaccard ≥
  0.8), quarantine (never indexed), monotonic versioning, freshness
  labels, immutable provenance events; admin-only API (POST /admin/ingest,
  GET /admin/ingestion/events); migration 0006 reversible and green on real
  PostgreSQL in CI.
- Embedding provider abstraction wired through the app with the same
  fail-closed gates as the chat provider (external embedding endpoints
  require full config + independent verification).

### Independent local inference (Task 4) — commit ad34d1c

- `LocalOpenWeightGateway`: configurable local endpoint + full identity
  tuple, LIVE served-model verification (GET /v1/models must report the
  bound identity), SSE streaming that never self-declares grounding, and an
  attestation that feeds the DIRECTIVE 004-A runtime-binding machinery.
  Disabled by default: requires full configuration + the independent-
  verification flag.
- Execution interfaces: POST /admin/research/inference/verify (live check
  + registry binding + audit) and POST /admin/research/training/execute
  (fail-closed: REFUSED without a configured local training runtime, and
  no training is claimed; submission recorded when configured). ChatGPT's
  Lumi Lab tools untouched and still green in CI.

### Commercial stack (Task 5) — commit e66093f

- Profile management, enumeration-proof account recovery (one-shot expiring
  hash-stored tokens), plan catalog + subscriptions (sandbox-labelled),
  usage metering, plan quotas enforced BEFORE chat processing (HTTP 429
  otherwise), admin aggregate metrics, payment provider abstraction with the
  offline sandbox default and the genuine Hubtel SANDBOX interface behind
  fail-closed gates (enable flag + credentials + HMAC webhooks).
- Migration 0007_commerce (password_reset_tokens, subscriptions,
  usage_events) reversible.

### Honest limits (updated)

No verified Ghanaian data ingested (candidate registry documented only);
corpus remains labelled synthetic fixtures. No model trained: the training
execution interface refuses without a configured runtime and no training
claim is made; inference/Hubtel are offline-sandbox only. No paid service,
no GPU, no production deployment. CI minutes are GitHub-hosted free tier.
Document attachments/analysis deferred (next backlog item, not blocked).

### Local verification snapshot (this session)

ruff clean; mypy clean (60 files); 274 backend tests; 8 browser tests
(3 API-level + 5 rendered-UI, all green locally); hosted CI green on
d9a83fe/a8d9c9f with the full chain above.

---

# DIRECTIVE 006 checkpoint (2026-11-29, feat/p2-commercial-release, PR #6)

## Session start state

Directive 005 was independently reviewed: 274 backend tests, 9 PostgreSQL
tests, 8 browser tests and 29 Lumi Lab tests green in hosted CI. ChatGPT
opened PR #5 (review/d005-commercial-safety @ 83b6911, stacked on P1) with
commercial release guardrails. Local sandbox had been reset between
sessions - environment rebuilt from the canonical public repository.

## Preservation and integration (verified before any new work)

- `git fetch --prune` + `git ls-remote` verified all five branches; ChatGPT
  commits 8ac7f80 (P0 head), da1a001 (P1 history) and 83b6911 (PR #5) all
  present on the remote.
- Hosted CI verified GREEN on PR #2 (8ac7f80), PR #4 (ae77637) and PR #5
  (83b6911) BEFORE integration, per the directive's order.
- PR #5 integrated into feat/p1-research-foundation by FAST-FORWARD only
  (ae77637..83b6911) - no force-push, no commit rewritten; pushed.
- Full-history credential scan clean (`git log --all -S` for token
  prefixes; worktree grep clean) - public-repo hygiene maintained.

## Implementation increments (each committed + pushed immediately)

1. `fe2e3f3` Task 1 backend: settlement-gated payment lifecycle
   (PaymentTransactionModel, pending->confirmed/failed/expired/cancelled/
   refunded, tenant-scoped idempotency, reconciliation, HMAC webhook,
   admin billing dashboards), credential-epoch session revocation, login/
   recovery abuse throttles, fail-closed secure email delivery. 30 new
   tests; existing billing tests updated to the settlement contract.
2. `36d0754` Task 1 frontend: BillingPanel (cedi formatting, pending-
   settlement actions, tenant ledger), AccountPanel (profile + security
   with explicit session-revocation confirmation), AdminBillingPanel,
   RecoveryDialog on login; Banner success/warning tones; card icon.
3. `392565e` Task 2: documents package (tenant-isolated content-addressed
   storage, extension+magic-byte validation, NoneScanner/ClamAV INSTREAM
   interfaces with fail-closed quarantine, six-type parsing with honest
   metadata-only images, prompt-injection detection+neutralization+
   untrusted-content wrapper, deletion, provenance). 30 new tests.
4. `65633e7` Task 3: workspace registry with computed honest availability
   (8 Lumi workspaces; unimplemented = unavailable with reasons), frontend
   WorkspacesPanel + DocumentsPanel.
5. `67cd517` Task 4: two-tier verification contract (EvidenceTier;
   served-name can never upgrade weights evidence), reproducible runtime
   manifests, tokenizer identity live probe, server-auth enforcement probe,
   validated training manifests (binding, permissions, resource caps,
   explicit execution authorization) - promotion restrictions preserved.
6. `c0a5b6f` Task 5: language registry (en + tw/ee/gaa/fat/dag corpus-
   pending), preferences, multilingual chat routing with honest unverified-
   language audit, anti-fabrication evaluation contract, honest speech
   interfaces. Fixed flaky clamd fake-server protocol alignment.
7. `2dce83e` Task 6: Docker packaging (non-root + healthchecks), staging
   compose, deploy/.env.staging.example, extended /ready subsystem checks,
   deploy/backup/restore/rollback/monitor scripts, global per-IP rate
   limiter, docs/PRODUCTION_READINESS.md (nine mandatory release gates).
8. `7f89f96` Hosted CI failure resolved: python-multipart was missing from
   pins (multipart upload endpoints); pinned 0.0.31 (audit-clean) and
   upgraded pypdf to 6.21.4 (CVE fixes); pip-audit fully clean.

## Local verification snapshot (this session)

ruff clean; mypy clean (77 source files); 361 backend tests green; frontend
tsc/eslint/next build green. All eight increments pushed to
feat/p2-commercial-release as made; PR #6 open against
feat/p1-research-foundation.

## Honest limits (unchanged and re-stated)

No verified Ghanaian data ingested; retrieval corpus remains labelled
synthetic fixtures. No model trained - training requires explicit operator
authorization AND a configured runtime; none exists. No paid services, no
GPU rentals, no live payments, no production deployment; the staging stack
is rehearsal only. Hubtel remains sandbox-labelled until the official
integration contract is verified and credentials authorized. Lumi Chat is
the only fully available workspace; Code/Vision/Studio/Voice/Agents are
labelled unavailable, not simulated.

## Hosted CI verification (final, DIRECTIVE 006)

Run 46282409396 + 46282404171 on commit 0283a9b (feat/p2-commercial-release):

- backend job: SUCCESS — 396 unit/API tests passed (SQLite), 10 real
  PostgreSQL integration tests passed against the 0008_d006 migration,
  8 genuine browser-to-FastAPI tests passed, with the strict gate
  assertions ("Verified N executed test cases, none skipped or failed")
  on both the PostgreSQL and browser suites. No skipped-step claims.
- frontend job: SUCCESS (lint + build).
- Release gates exercised: dependency install from pins, ruff over
  src/tests/scripts/alembic, mypy, real-PostgreSQL migration+integration,
  browser E2E, bun audit for the frontend.

Failures resolved along the way (each pushed immediately):
1. python-multipart missing from pins (multipart uploads) → pinned 0.0.31
   (audit-clean) + pypdf 6.21.4 (CVE fixes); pip-audit fully clean.
2. deploy/.env.staging.example swallowed by the .env.* ignore rule →
   !.env.*.example exception; template now versioned.
3. PyYAML test dependency absent in CI → compose file checked structurally.
4. Missing 0008_d006 Alembic migration for the new schema (PostgreSQL CI
   applies migrations; SQLite dev path did not need it) → migration added
   and verified green on real PostgreSQL locally before push.
5. Alembic lint (import order, line length) → fixed.

HEAD at final docs commit: c310709 → d5c0bde → 98e92a0 → 0283a9b (+ docs
follow-up). PR #6 description updated with the full task-by-task summary
and the honest limits section.

### Independent Directive 006 follow-up
Hosted CI run 46282938556 on a5b8528 independently confirmed 396 unit/API, 10 PostgreSQL, 8 browser, and 29 research tests passing. PR #5 is merged into P1. Review found an unsafe recursive tenant-directory deletion, shared content-addressed blob deletion, ambiguous scanner verdict handling and unbounded route-level read. Corrected on review/d006-document-safety: scoped unlink, reference check under tenant lock after metadata commit, unique temporary blob writes, fail-closed non-development uploads, real clamd response framing, bounded read and safe attachment filenames. Storage smoke checks run in a disposable directory; new API regressions require hosted CI. Orphan cleanup after filesystem failure, compressed-file parsing resource isolation, verified inference artifacts, real payment settlement and Docker staging rehearsal remain gates. No deployment or paid service activation.

## DIRECTIVE 007 checkpoint (2026-11-30, feat/d007-integrated-capabilities)

### Branch consolidation (Task 1) — DONE
Hosted CI on PR #7's head 284d8f4 failed ONLY the backend lint gate (ruff
I001). Fix commit 12be630 landed ON TOP of 284d8f4 (ChatGPT's commit
preserved verbatim; no force-push). PR #7 CI green (runs 46291374976 /
46291368955). Integration: P2 fast-forward a5b8528..12be630; canonical
main received merge commit 912a0334 (parents b94cf3b + 12be630); P0/P1/P2
pointers fast-forwarded to verified descendants; PRs #2/#4/#5/#6/#7 all
MERGED; PR #3 (Lumi Lab) preserved open as the independent research line.

### DIRECTIVE 007 capability increments (Tasks 2-8) — all pushed
Incremental commits on feat/d007-integrated-capabilities, each with local
lint (ruff 0.17.6) + mypy (2.4.1) + full SQLite suite green before push:

- 21e63a5 Task 2 documents: bounded parsing + decompression-bomb guards,
  deterministic analysis interfaces, orphaned blob reconciliation.
- 2221ea0 lxml pin (CI dependency break; later corrected to 6.1.3).
- 3ad4057 Task 3 Lumi Code (multi-file projects, revisions, diffs,
  detection, static checks, scaffolds; gated execution/GitHub/model
  interfaces).
- fefe0e7 Task 5 integrity: independent on-disk weight/tokenizer hashing,
  enforcement beyond flags (missing/stale/mismatched REFUSES), training
  authorization operator+scope binding, non-finite limit rejection,
  checkpoint file verification.
- 5b2966c Task 4 research workflow (sessions/collections, registry
  discovery adapter + honest external interface, credibility, citations,
  evidence conflicts, deterministic reports + export).
- 4613a32 + a9c2946 Task 6 media (nine capability interfaces, empty
  registry, job lifecycle/budgets/cancellation, tenant-isolated assets).
- 270d6ff Task 7 agents (registry, checkpoints, approvals with separation
  of duties, cancellation, budgets, auditing, result validation).
- 985627e Task 8 staging rehearsal (hosted isolated Docker rehearsal
  workflow + local real-PostgreSQL migration rehearsal + record doc).

Local verification at last commit: 506 SQLite tests passed, 10 real
PostgreSQL integration tests passed (migration chain 0001-0012 with
downgrade/upgrade reversibility), ruff + mypy clean, pip-audit clean.

### Honesty state after DIRECTIVE 007
No fabricated references, outputs or accuracy numbers anywhere: web
research discovery refuses without a verified provider; media generation
refuses without a provider; agent external-write tools are unimplemented
and approval-gated; document QA/OCR/code explanation/code execution all
refuse with concrete reasons; ghanaian-voice validates language support
only. Lumi Chat remains the only fully-available workspace; Lumi
Documents/Research/Code are partial with explicit not-available lists;
Vision/Studio/Voice/Agents expose interfaces labelled unavailable until a
real provider is wired. No paid services, GPU rentals, live payments or
production deployments. Production promotion stays disabled.

## Final hosted verification on canonical main (DIRECTIVE 007 complete)

PR #8 merged (merge commit e4cf3fc2). Both hosted workflows SUCCESS on
merged main:

- Foundation CI run 46299274866 (e4cf3fc2): SUCCESS — full backend suite
  (SQLite), 10 real-PostgreSQL integration tests over migration chain
  0001-0012, 8 Playwright browser tests, 29 independent research tests,
  ruff, mypy, pip-audit --strict (zero known vulnerabilities), frontend
  lint + build. No skipped gates.
- Staging rehearsal run 46299274774 (e4cf3fc2): SUCCESS — the complete
  Docker application verified in isolated hosted CI: fresh-PostgreSQL
  clean migrations, migration rollback + re-upgrade, non-root container
  (uid 999), document-storage permission probes, health/readiness,
  frontend/backend network bindings, backup + restore with DISPOSABLE
  data (pre-backup credentials authenticate against the restored
  database), end-to-end authenticated journey.

Rehearsal-caught defects fixed along the way (each a REAL defect the
rehearsal surfaced, fixed immediately):

1. Dockerfile.frontend builder: corepack does not provide bun ("bun: not
   found", exit 127) — builder switched to the official bun image.
2. Rehearsal registration used a .invalid address (email-validator
   refuses special-use TLDs, 422) — deliverable-shaped disposable
   address adopted.
3. Backup manifests were not sha256sum -c compatible (header line +
   hash-second format) — scripts/backup.sh AND the rehearsal workflow
   fixed; restore verification now actually usable.

Security posture unchanged: no tokens/credentials in history (rescan
below), no paid services, GPU rentals, live payments, fabricated results
or production deployments. Production promotion stays disabled. Lumi Lab
research (PR #3) remains preserved on its own branch.

### Independent research: LUMI-BASELINE-001
Executed actual SmolLM2-135M-Instruct inference on free standard hosted CPU CI, run 46319036595, source 24805ae. Pinned public snapshot, publisher weight SHA-256 verified. 24 public synthetic development cases: 2/24 exact (8.33%), 0 missing; qualification rejected. Raw predictions, runtime environment, snapshot manifest and provenance stored in docs/research/evidence/LUMI-BASELINE-001. No weights retained, no training, no commercial data or deployment. This supersedes the earlier isolated-environment download blocker for this small baseline only. Actual Ghana-language evaluation and larger model comparison remain pending.

## DIRECTIVE 008 checkpoint (2026-11-30) — Task 1 complete

Directive 007 remains independently verified (main 02adfea; hosted Foundation CI
run 46299274866 + staging rehearsal run 46299274774; 553 tests across suites).
DIRECTIVE 008 work proceeds on feat/d008-genuine-ai-capabilities.

Integrated after verification (no force-push, all ChatGPT commits preserved):
- PR #10 (review/d007-artifact-binding 9e13aa0) — model artifact security
  corrections; hosted Foundation CI green before merge (runs 46319141900,
  46319136662).
- PR #9 (research/hosted-smollm-baseline 4c06f45) — hosted SmolLM2 baseline
  evidence preserved in-repo; qualification FAILED (2/24) recorded as-is.

Task 1 (genuine AI inference integration) implemented:
- Isolated serving runtime with OpenAI-compatible surface + /v1/identity
  live proof-of-loaded-weights endpoint; engine must genuinely read artifact
  bytes (loaded-bytes evidence cross-checked against independent on-disk
  verification); immutable artifact binding with two-tier tamper detection
  (stat-level + full re-hash, sticky poisoning); resource controls (size
  ceiling, concurrency, token + wall-clock budgets); cancellation; context
  management (bounded history, oversized single message refused); health
  monitoring; standalone process launcher scripts/serve_local_model.py.
- Gateway upgraded: verify_loaded_weights() + served-loaded-weights
  evidence tier; mismatched /v1/identity poisons the gateway.
- LUMI-BASELINE-001 integrated into the central model registry through a
  fail-closed ingest gate (full in-repo hash chain verified: canonical
  snapshot hash, benchmark hash, runner hash, score arithmetic, license,
  honesty flags); run is external_execution — never promotable.
- 48 new tests (test_serving_runtime_d008.py, test_baseline_ingest_d008.py);
  full local backend suite 557 passed; ruff + mypy clean.

Security posture unchanged: no paid services, no GPU rentals, no weights
committed, no fabricated results, no production deployment. Production
promotion stays disabled. The deterministic artifact-hash engine is
labelled non-neural everywhere it is reported.

## DIRECTIVE 008 checkpoint (2026-11-30) — Task 2 complete

Lumi intelligence routing live: deterministic capability classification for
the seven platform capabilities; pure-arithmetic messages route to the
verified dual-method calculation tool (decimal + exact-rational agreement
required before any result is reported); code-generation and Ghanaian
translation answer with honest refusals (no code-capable model provider
wired; no translation engine); the route SSE frame surfaces every routing
decision; the evidence citation guard continues to govern evidence-grounded
answers while tool answers use their own integrity contract. Routing API
endpoints (/routing/analyze, /routing/calculate) authenticated. 57 new
tests; 614 total local backend tests green; ruff + mypy clean.

## DIRECTIVE 008 checkpoint (2026-11-30) — Task 3 complete

Advanced knowledge retrieval live: deterministic reranking fused into the
hybrid retriever (phrase/term/numeric/proximity coverage + length
normalization); freshness tiers with bounded decay; document-level
provenance for every passage; cross-source numeric conflict detection (no
verdict on who is right); claim-level citation validation (per-claim
statuses with supporting chunk ids and markers); the full pipeline exposed
at POST /knowledge/retrieve with claim validation at POST
/knowledge/validate-claims. Approved-source acquisition workflow with
fail-closed gates (approved source, retrieval permission, exact-host match,
SSRF guard), audited proposals, and a REFUSING default fetcher - no
unauthorized ingestion is possible and no external fetch capability is
active. 36 new tests; 650 total local backend tests green; ruff + mypy
clean.

## DIRECTIVE 008 checkpoint (2026-11-30) — Task 4 complete

LoRA/QLoRA execution infrastructure completed: the training executor runs
the full lifecycle (submission gates re-verified on the runtime side -
dataset/model binding hashes, manifest hash equality, authorization block,
backend availability; step scheduling with loss/token records;
content-addressed checkpoints; interruption recovery from VERIFIED
checkpoints with tamper refusal; budget enforcement; evaluation; adapter
export with content hashes; reproducible job state across executor
restarts). The genuine torch-peft backend refuses to construct without
torch/peft/transformers (fail-closed, no substitution); the labelled
deterministic-reference backend exercises the pipeline only and flags
genuine_training=False everywhere. The standalone training-runtime service
implements the /jobs contract in its own process. Training stays disabled
until the model, dataset, resource and authorization gates pass. No
duplication of ChatGPT's model comparison experiments. 21 new tests; 671
total local backend green; ruff + mypy clean.

## DIRECTIVE 008 checkpoint (2026-11-30) — Task 5 complete

Multimodal research + adapters complete: commercially usable open-weight
candidates verified per capability (PaddleOCR/Tesseract; SmolVLM2/
Qwen2.5-VL; FLUX.1-schnell; Whisper/faster-whisper/Moonshine/Qwen3-ASR;
Kokoro/Magpie; MADLAD-400/M2M-100/Opus-MT/Aya) with non-commercial
candidates explicitly EXCLUDED (NLLB-200, FLUX.1-dev, Tower); the
Ghanaian-language speech gap documented honestly. Runtime adapters
implemented (transformers vision, tesseract with engine-binary gate,
diffusers, whisper ASR, kokoro TTS, MADLAD translation) - all local-only,
fail-closed without engines, binding operator-provisioned weights with
provenance. GENUINE OCR executed in tests via the installed tesseract
engine. Catalog endpoint serves the research (research-only). Registry
stays empty; no downloads onto the shared VPS; no paid services. 16 new
tests; 687 total local backend green; ruff + mypy clean.
### Independent research: LUMI-BASELINE-002
Actual Qwen3-0.6B offline inference completed on standard hosted CPU run 46329044465. 5/24 strict exact matches (20.83%), 0 missing; mean 1.063s, median 1.044s, total generation 25.502s. Evidence in docs/research/evidence/LUMI-BASELINE-002. No production qualification or training.

## DIRECTIVE 008 addendum checkpoint (2026-11-30) — A/B/C/D complete, Tasks 6-7 complete

ChatGPT independently reviewed remote commit 1631261 (hosted CI run
46325854432: 686 passed, 1 failed - missing pytesseract; issue #12) and
issued the mandatory engineering addendum. All five sections are now
implemented on feat/d008-genuine-ai-capabilities:

- ADDENDUM D: PR #11 merged; the exact executed runners preserved
  per-baseline inside the evidence dirs (verified by hash, immune to the
  live runner evolving); LUMI-BASELINE-002 ingested through the
  generalized fail-closed gate - Qwen3-0.6B 5/24 (20.83%) qualification
  FAILED, recorded exactly; NEITHER SmolLM2 (2/24) NOR Qwen3-0.6B is
  approved for production.
- ADDENDUM A (issue #12): audited OCR pins (pytesseract 0.3.13, Pillow
  13.0.0 - 11.3.0 carried five advisories), hosted CI provisions and
  verifies the actual tesseract binary + eng traineddata explicitly, and
  a REAL OCR execution test (render -> read back) runs behind that gate.
- ADDENDUM C: consistent weight-only hashing (standard snapshots now pass
  the identity comparison), separate tokenizer verification (hash + expect
  + refuse), offline-only loading + disabled remote code (asserted on the
  real from_pretrained calls), safetensors enforcement, GENUINE
  TextIteratorStreamer streaming (equals non-streaming generation), and
  effective cancellation via an in-loop StoppingCriteria. Executed for real
  on CPU torch against a locally-built safetensors artifact.
- ADDENDUM B (PR #13): the fail-closed correction is preserved in
  substance (no verified dataset -> no execution, forever); the genuine
  backend now consumes the VERIFIED dataset artifact (per-item sha256 +
  binding hash), tokenizes the verified train examples, separates
  train/validation/independent-test, runs REAL supervised fine-tuning
  (forward/backward/optimizer/scheduler over deterministic seeded order),
  distinguishes LoRA from actual QLoRA (4-bit bitsandbytes on CUDA only -
  refuses otherwise), checkpoints adapter tensors + optimizer + scheduler
  + RNG state, restores them on resume, and the UNINTERRUPTED-vs-RESUMED
  consistency is verified for real (identical losses + identical final
  adapter hash). A hosted CI job (genuine-ai) independently verifies the
  genuine suites on standard public CPU infrastructure.
- TASK 6: markdown/tables/math/code rendering (hand-rolled, XSS-safe),
  conversation search, attachments through the REAL document pipeline with
  routing kinds, honest capability+model selector with live routing chip -
  all browser-verified against the rendered production UI (12 browser
  tests green).
- TASK 7: DISTRIBUTED rate limiting (database window shared across
  processes/replicas, proven across two complete app instances; fail
  closed on an unreachable store) + parser PROCESS isolation (worker pid
  recorded, crash quarantines, hang bounded). The other five security
  items were in place and are re-verified.

Local verification: backend suite 739 passed (687 -> 739 across the
addendum increments); browser 12 passed (rendered production UI);
integration 10 passed (embedded PostgreSQL); independent research suite
OK; ruff + mypy clean; frontend tsc + eslint clean.

Remaining: complete hosted Foundation CI (including the genuine-ai job)
and the Docker staging rehearsal on the branch, then consolidate into
main and refresh the DR artifacts. No live payments, no paid GPU
services, no unapproved datasets, no fabricated training claims, no
unverified production deployment. Production promotion stays disabled.

### Independent research: LUMI-BASELINE-003
Executed Qwen3-1.7B on hosted CPU run 46344189288. 14/24 strict exact matches (58.33%), 0 missing; mean 2.502s, median 2.390s, total generation 60.055s. Evidence in docs/research/evidence/LUMI-BASELINE-003. No production qualification or training.

## DIRECTIVE 009 checkpoint (2026-11-30) — LUMI-BASELINE-003 integrated

Session start state (verified): canonical main at 3cd0865 (DIRECTIVE 008
complete: hosted Foundation CI + Docker staging rehearsal both green),
PR #14 (research/qwen3-1p7b-baseline, LUMI-BASELINE-003) and PR #15
(review/d008-training-runtime-safety) open on top of it.

- LUMI-BASELINE-003 evidence MERGED to main (2e79b45, merge commit
  preserving ChatGPT's ffdfc29 + 1bfcfc5): Qwen3-1.7B, 14/24 strict
  exact matches (58.33%), genuine CPU inference on the verified pinned
  Apache-2.0 snapshot (revision 70d244cc), hosted run 46344189288.
  Historical experiment hashes and preserved evaluation scripts untouched
  (the only research/lumi_lab change is the additive ALLOWED-set entry).
- Ingest gate binding added (feat/d009-baseline003-ingest): QWEN17_BASELINE
  spec verifies the in-repo hash chain (snapshot manifest hash, frozen
  benchmark hash, preserved per-baseline runner hash, per-domain score
  arithmetic, prediction counts) and records the executed result EXACTLY
  (14/24, external_execution, can never promote). All three baselines
  (001: 2/24, 002: 5/24, 003: 14/24) bind the same frozen public suite
  and remain unqualified for production. 11 new regression tests (29 in
  the file); ruff + mypy clean.
- PR #15 review: the training runtime security corrections are genuine
  (every job operation authenticated, serialized single-job admission,
  strong-secret requirements). The ONLY CI defect was one E501 docstring
  line; fixed on the branch (a1e5582) — awaiting green hosted CI before
  merging into main, per the directive's sequencing.

Next: merge PR #15 after green CI; then Task 1 (training integrity) and
the remaining DIRECTIVE 009 tasks.

## DIRECTIVE 009 checkpoint (2026-11-30) — Task 1 complete, Task 2 core complete

Task 1 — COMPLETE training integrity (all nine requirements, each with
dedicated regression tests):

1. Immutable dataset split binding (`dataset_splits_sha256` verified at
   submission AND begin; split swaps refuse with `splits binding
   mismatch`).
2. Duplicate + near-duplicate detection crossing training/evaluation
   boundaries (word-set + shingle Jaccard >= 0.8; contamination records
   refuse execution).
3. Safe checkpoint serialization: safetensors + canonical-JSON
   container replaces torch.save / torch.load(weights_only=False);
   int-key optimizer states, tuples and RNG states round-trip losslessly;
   uninterrupted-vs-resumed consistency re-proven on the safe format.
4. Checkpoint artifacts bound to exact job + manifest at write, restore
   AND the recovery gate (cross-job/cross-manifest restoration refused).
5. Failed training states persist reliably (atomic temp+fsync+replace
   writes; begin/step/resource failures record status + reason first).
6. Measured CPU-time, wall-clock and memory budgets enforced each step;
   GPU-memory ceiling in the genuine backend.
7. Complete ML stack pinned (requirements-ml.txt) and audited in CI with
   ZERO pip-audit advisories: upgraded to torch 2.15.0+cpu /
   transformers 5.24.1 / peft 0.22.0 (the prior pair carried 46); two
   transformers-5 compatibility fixes; all genuine suites re-verified.
8. Isolated single-job workers (`worker.py`) + controlled multi-worker
   scheduling (`workers.py`): one job per process, private workdir,
   bounded admission with queueing, ground truth from persisted state.
9. Durable cancellation + recovery across process restarts: persistent
   `cancel.requested` marker honored by any process sharing the workdir,
   consumed when honored; stale `running` states become recoverable
   `interrupted` at executor start.

Task 2 — Ghana National Knowledge Engine core (branch commits):

* sector registry (education/agriculture/economics/business/law/
  healthcare/engineering/taxation/public-services);
* licensing + COMMERCIAL-USE review (fail-closed: commercial use never
  inferred from public accessibility; training permission requires the
  commercial-use determination with rationale);
* INCREMENTAL indexing (unchanged chunks keep their rows AND computed
  embeddings; only added/removed chunks touch the index);
* human content review (fail-closed serving gate: real content serves
  only with an APPROVED review; synthetic fixtures stay exempt);
* authorized training-dataset export with the split assignment bound
  through the Task 1 integrity module (all gates enforced + audited);
* admin API: source review, content review (+history), export endpoints.

Local verification: 835 unit tests green (739 -> 835 across the session);
ruff + mypy clean. CI fix in flight: the genuine-ai install now pulls
torch from the CPU wheel index and the pin file from PyPI (the single
index can only host torch).

Remaining DIRECTIVE 009 work: acquisition-worker execution, LumiBench-GH
expansion (Task 3), model-powered application integration (Task 4),
multimodal review (Task 5), commercial readiness (Task 6), release
preparation (Task 7), branch consolidation into main after green CI.

## DIRECTIVE 009 session close (2026-11-30) — main consolidated @ 2e47f3f

Canonical main carries the session's work, HOSTED-VERIFIED: Foundation CI
run 46355126477 SUCCESS + Docker staging rehearsal run 46355126535
SUCCESS on the merge commit. Branch Foundation CI (46354370148) was
green before consolidation. DR artifacts refreshed with checksums and
verified; worklog updated; token-leak scan clean.

Session totals: unit tests 739 -> 835; 2 hosted PRs integrated + the
LUMI-BASELINE-003 ingest gate; DIRECTIVE 009 Task 1 COMPLETE (nine
training-integrity requirements, each with dedicated regressions);
Task 2 CORE (sector registry, commercial-use review, incremental
indexing, human-review serving gate, authorized training-dataset
export + admin API).

Next session start point (see docs/EXECUTION_BACKLOG.md): approved
acquisition-worker execution loop; Task 3 (LumiBench-GH expansion);
Task 4 (genuine model-powered application); Task 5 (multimodal review);
Task 6 (commercial readiness); Task 7 (release preparation). No live
payments, no paid GPU services, no unapproved datasets, no fabricated
training claims, no unverified production deployment - unchanged.

## DIRECTIVE 009 CONTINUATION session (2026-11-30) — main @ 8eec215

ChatGPT's independent verification confirmed: canonical main at 16df023,
Foundation CI + Docker staging rehearsal green, PRs #14/#15 merged.
PR #17 (index-preservation corrections) was reviewed in full and merged
after CI success (1811218), then hardened with the ordered engineering
corrections the directive required: near-duplicate revisions are ingested
never discarded, content approvals bind to immutable hashes + versions
(migration 0015), and hung training steps can no longer bypass per-step
checks (max_step_seconds watchdog + force_exit, scheduler SIGKILL with
durable budget_exceeded markers, file-based log drainage, restart-proof
worker directory isolation).

The remaining DIRECTIVE 009 tasks were then COMPLETED, each increment
committed and hosted-verified before the next:

* Task 2 COMPLETE — acquisition worker loop (execution-time gate re-runs,
  transient-only bounded retries, SafeNetworkFetcher connect-time SSRF
  re-validation, freshness monitoring + admin API, ingestion verification,
  expanded sector registry).
* Task 3 COMPLETE — LumiBench-GH benchmark management (suite versioning
  public-dev/private-held-out, author-reviewer independence, contamination
  detection, privacy-preserving held-out evaluation, genuine qualification
  gates; migration 0016).
* Task 4 COMPLETE — model-powered applications (tenant-authorized
  document attachments with verified content as provider evidence; derived
  capability routing; provider-backed document QA with citation-guard
  verdicts).
* Task 5 COMPLETE — text-to-video adapter + Ghanaian-language speech seam
  (fail-closed declared-coverage validation; nothing fabricated).
* Task 6 COMPLETE — Hubtel contract verification workflow gating production
  paid checkouts (migration 0017; HubtelProductionProvider doubly gated).
* Task 7 COMPLETE — executable resource sizing + comprehensive UAT driver
  and runbooks.

Hosted CI: every session commit (3387db8, 0c2c75c, 52e0d1a, e188b46,
12ce997, ad2053b, b42c678) is green on backend/frontend/genuine-ai/
docker-rehearsal (the one backend failure on 0c2c75c was mypy strict —
fixed in e188b46 before the following increment). Local verification at
close: 911 unit tests, mypy clean (126 files), ruff clean, migrations
0015-0017 applied end-to-end from scratch.

Independent research observed WITHOUT modification: PR #16 (Qwen3-4B
BF16 CPU baseline) completed all checks green — 21/24 (87.5%) on the
frozen 24-case suite. The PR remains open for ChatGPT's evidence
integration; no experiment was duplicated or modified; all previous
experimental evidence preserved (PR #9 2/24, PR #11 5/24, PR #14 14/24,
PR #16 21/24 observed).

Constant rules unchanged: no paid GPU services, no live payments, no
unauthorized datasets, no fabricated capabilities, no unverified
production deployments. Production deployment remains blocked by the
release gates (docs/PRODUCTION_READINESS.md).

### Independent research: LUMI-BASELINE-004
Retrieved completed hosted run 46356733165, Qwen3-4B BF16 CPU. Independently recomputed evidence and score: 21/24 strict exact matches (87.5%), zero missing, mean generation 35.440s on this runner, peak process RSS 8.022 GiB. Preserved original executed runner, snapshot and raw predictions in docs/research/evidence/LUMI-BASELINE-004. Added central registry spec and result hash pin; synthetic external evidence never production qualified. No historical evidence modified. Research PR #16 awaiting full hosted verification of the integration.

## DIRECTIVE 010 session (2026-11-30) — Task 1 complete, PR #16 integrated

Integration: PR #16 (ChatGPT's LUMI-BASELINE-004 Qwen3-4B BF16 evidence)
VERIFIED against the directive's claims (21/24 = 87.50%, peak 8.02 GiB,
mean 35.440s, Apache-2.0, pinned revision) and MERGED after hosted
Foundation CI success on its head (84b82af): main is now 58ed092. PR #18
(LUMI-ADAPT-001) and PR #3 remain OPEN and untouched; all historical
evidence (PR #9 2/24 -> #11 5/24 -> #14 14/24 -> #16 21/24) preserved.

Task 1 (genuine integrated AI runtime) COMPLETE on branch
feat/d010-task1-runtime:
* Staged journey 14/14 OK on REAL pretrained weights
  (SmolLM2-135M-Instruct @ 12fd25f7, Apache-2.0): evidence at
  deploy/staging_journey/20261130T092507Z/. Grounded turn TTFT 0.79s /
  4.18s total; serving process peak RSS 1.5 GiB; concurrency 3 (honest
  CPU serialization recorded); the fail-closed citation guard REPLACED
  the tiny model's unverifiable draft (that replacement is a PASS of the
  integrity contract, not a failure of the journey).
* Fail-closed artifact provisioning (license allow-list + in-repo license
  evidence + manifest hash; manifest.json excluded from identity hashes).
* Quantization: torch dynamic int8 implemented + measured; honest
  non-results recorded (docs/QUANTIZATION_RESEARCH.md); serving disabled
  until a quantized candidate passes the evaluation gates.
* GENUINE DEFECT FIXED: prompts beyond the model's positional capacity
  used to wedge the serving stream forever (unbounded streamer wait after
  a pre-first-token worker crash). Now: honest fast refusal (real
  tokenizer vs recorded positional capacity), bounded streamer waits,
  worker crashes surfaced, failures counted. Regressions added.
* Local gates at commit: 942 tests green; ruff + mypy (128 files) clean.

Constant rules unchanged: no paid GPU services, no live payments, no
unauthorized datasets, no confidential held-out data published, no
fabricated results, no unverified production deployments.

## DIRECTIVE 010 session (2026-11-30) — Tasks 1-7 COMPLETE on feat/d010-task1-runtime

Tasks 2-7 committed on branch feat/d010-task1-runtime (9003a75, 89d4618,
5bb6710, 74b3ed4, 5f8aaf9, Task 7 commit), each with local gates green:

* Task 2 — Ghanaian acquisition candidates registered with verified
  rights findings; ingestion blocked by design until written approvals
  + human review (fail-closed tests enforce zero authorized candidates).
* Task 3 — independent evaluation: LumiBench-GH dev axes expanded;
  confidential held-out gate (dual-digest, sealed, no-content-leak
  tests) is the ONLY production qualification path.
* Task 4 — Ghanaian language evaluation harness: tokenizer fertility,
  chrF/exact-match, genuine WER/CER, comprehension MC; Ga/Fante/Dagbani
  references REFUSED until native-authored references exist.
* Task 5 — multimodal: OCR round-trip (tesseract) + TTS execution
  (espeak-ng) verified against independent expectations; ASR/vision/
  image/video reported UNAVAILABLE with reasons (nothing pretended).
* Task 6 — user feedback + incident reporting (migration 0018):
  authenticated, tenant-scoped, platform-admin triage, audited
  transitions; feature requests can never be incidents.
* Task 7 — commercial infrastructure (migration 0019): invoice engine
  (one settlement-gated path to paid; no double billing; explicit tax;
  audited lifecycle) + controlled-beta program (caps/expiry/revocation,
  pinned-terms consent, code-free audits) + docs/BETA_TERMS.md +
  docs/COMMERCIAL_INFRASTRUCTURE.md.

Verification at close: 989 local unit tests green (9 new commercial
tests); ruff + mypy (135 files) clean; tests/integration green on real
PostgreSQL (0001 -> 0019 upgrade head, full journey, downgrade/upgrade
reversibility). A duplicated-backlog defect (repeated D010 task blocks
after line 749) was found and corrected during Task 7 documentation.

Branch state at close: feat/d010-task1-runtime = 7 task commits ahead of
origin/main 58ed092, awaiting push + PR + hosted CI verification before
any merge. PR #18 (LUMI-ADAPT-001) and PR #3 remain OPEN and untouched.

Constant rules unchanged: no paid GPU services, no live payments, no
unauthorized datasets, no confidential held-out data published, no
fabricated results, no unverified production deployments.

### Independent research: LUMI-ADAPT-001 complete
Actual pretrained Qwen3-0.6B LoRA adaptation succeeded on hosted CPU run
46370927956 (c7155da). 72 steps; 36/12/18 synthetic examples in separate
templates; 0/18 before, 18/18 after; validation loss 7.467457 to 0.003570.
112 adapter tensors changed. Adapter digest recorded but weights not retained.
Result is narrow synthetic format learning, not Ghana expertise or a
production-qualified model. Evidence and independent verification script
preserved in PR #18; integration requires hosted CI. No historical baseline
evidence altered. Next research gate: broader task generalization, regression
on untouched capability cases, and measured inference cost.

## DIRECTIVE 011 checkpoint (2026-11-30, session close)

- main: 0567564 -> e8b2ae7 (PR #21 merged: Task 1 commercial integrity
  + ChatGPT PR #20 integrated; PR #18 evidence preserved at bc33418).
- Task 1 COMPLETE (hosted-verified): duplicate-period guards, exact
  intent binding, Numeric(12,2) money, refunds + credit notes,
  production sandbox rejection, beta concurrency fixes, genuine-PG
  concurrency suite; UoW flush-order defect found + fixed.
- Task 2 protocol complete; benchmark NOT RUN (llama.cpp clone stalled
  in sandbox; zero numbers claimed). Operator procedure in STATUS.md.
- Tasks 4-6 protocol/package docs complete (PR #23): language
  evaluation protocol, qualification protocol (six gates), beta
  deployment package with blocking capacity gate.
- Task 7 audit + fixes complete (PR #22): honest partial-workspace
  labels, composer hint, DocumentsPanel API_ROOT defect, 2FA + API-only
  labels. Remaining UX backlog recorded.
- Migrations: head 0020_d011_commercial_integrity.
- Open PRs at close: #22, #23, #24 (Foundation CI running); #25 (this
  checkpoint).
- Next session: merge open PRs after hosted green; measure CPU
  optimization on a network-capable host; stand up confidential
  language corpora + reviewer panel; capacity review before any beta
  deployment.

## DIRECTIVE 011 — CONTINUE FROM CURRENT CHECKPOINT session (2026-11-30)

Branch feat/d011-operational-runtime-corrections off canonical main
68d0dac (PR #23 + #24 merged; 1,025 hosted test executions across five
suites - verified before session start).

* Task 1 COMPLETE: six operational runtime corrections (streaming
  artifact hashing without whole-file retention; canonical transformers
  5.x dtype loading with native BF16; model-native chat-template
  rendering with thinking disabled; special-token removal from streamed
  output; verbatim-evidence + concrete citation instructions; honest
  answered/incorrect/safe-refusal separation), each pinned by
  regressions. Complete Qwen3-0.6B operational journey repeated with
  BOTH evidence sets preserved: pre-correction serving OOM-kill at
  3.41 GiB anon-rss during load (whole-file retention + FP32 upcast +
  deprecated torch_dtype warning captured); post-correction ALL 14
  steps OK (BF16 native, 1.07 GiB idle / 2.06 GiB peak, chat-template
  mode evidenced, doc QA answered-correct with verbatim quote + [1]
  citation, outcomes: 2 answered-correct, 0 incorrect, 1 safe refusal).
  Citation/security gates untouched.
* Task 2: PR #26 (LUMI-CPU-OPTIM-001, fab06bc) observed, untouched.
* Task 3 COMPLETE: native-speaker review workflow implemented per the
  language protocol §3-§5 (consent + paid compensation before review,
  five per-item tasks, two-reviewer agreement + third-reviewer
  resolution, append-only JSONL log refusing public-tree paths, corpus
  construction with rights gates, aggregate-only stats). GENUINE
  blockers recorded as data: no reviewer panel, no licensed datasets for
  any of the five languages.
* Task 4 EXECUTED: HELDOUT-RUN-001 - the actual Qwen3-0.6B against the
  confidential held-out suite through the approved mechanism (sealed
  digest; per-item answers outside the repo). 4/14 recomputed from recorded axes (original headline 6/14); comprehension 1.00,
  coding 0.50, citation 0.50, factual/numerical/translation/safety 0.00.
  Production qualification gate NOT GRANTED; independent review pending
  (G2); no capability claimed.
* Task 5 COMPLETE: genuine application-level beta admission (middleware
  gate in enforced mode + invitation-only registration + participation
  revocation via migration 0021) and the ACTUAL isolated beta-overlay
  rehearsal workflow (TLS/nginx/migrations/connectivity/resource
  limits/full admission journey/backup-restore/teardown, disposable
  rehearsal-only certificates). NOT deployed on the shared VPS - signed
  capacity review + model-serving config still blocking.
* Task 6 COMPLETE: functional interfaces for feedback, Lumi Code, Lumi
  Research, document analysis surfaces, attachment_document_ids wiring;
  PARTIAL workspaces open real surfaces; desktop+mobile E2E journey
  test added; unavailable capabilities stay honestly labelled.
* Local close: 1,060 unit tests green; ruff + mypy clean; frontend
  tsc + eslint clean. Hosted CI + beta rehearsal verification of the
  branch is the next step (push + PR); deployment gates unchanged.

No paid infrastructure, live payments, unauthorized datasets,
fabricated results or premature deployment - unchanged.

## CHECKPOINT — DIRECTIVE 011 recovery + final integration (2026-12-01)

Session state: recovered from the verified bundle (rev-list 68d0dac..4b15d2e
= exactly seven commits; fsck clean), then executed the integration tasks on
a NEW branch on top (feat/d011-llamacpp-integration); the seven-commit
branch feat/d011-operational-runtime-corrections is preserved untouched at
4b15d2e for ChatGPT's authenticated push.

Genuine results this session (no fabricated numbers; environment: 2 vCPU,
3.9 GiB RAM, 4 GiB cgroup rehearsal sandbox):

* Genuine llama.cpp runtime INTEGRATED as the third engine kind and
  served through the unchanged verified gateway contract: streaming
  GGUF hash verification (identical record set to the gateway's own
  recomputation), authenticated streaming, GGUF-embedded chat template
  with thinking disabled, special-token-stripped genuine token
  streaming, cancellation that aborts server-side compute, real
  /tokenize-based context management, /proc memory evidence.
* Complete operational application journey with Qwen3-4B Q4_K_M
  (Qwen/Qwen3-4B-GGUF, Apache-2.0, sha256 7485fe6f...34fdf5): ALL 14
  steps green; evidence deploy/staging_journey/20261201T014402Z.
* Confidential held-out qualification HELDOUT-RUN-002 executed through
  the genuine runtime: 8/14 recomputed from recorded axes (original headline 9/14); production qualification gate NOT granted
  (factual-accuracy, numerical-reasoning, translation,
  citation-fidelity, safety below 0.70). Answers stay outside the
  repository; nothing was re-scored or tuned after the fact.
* Every failed axis investigated (sanitized report: hallucination,
  budget truncation x2, hedged meta-answer, citation-format mismatch,
  fabrication-request compliance). Remediation candidates recorded for
  a future genuine re-run ONLY.
* Performance measurements recorded with full host disclosure:
  ~4.3-4.5 tok/s decode (512-token responses), prefill ladder
  4.1/11.8/19.4s at 135/445/817 tokens, sustained 2-client
  concurrency 5.19 tok/s aggregate, llama-server RSS 2.85 GiB peak.
* Local verification: ruff clean, mypy clean (140 files), 997 backend
  tests green locally (browser suite requires hosted runners).
  One pre-existing date-boundary flake documented (monthly invoice
  sequence at month rollover) - unrelated to the integration.

Next steps (ChatGPT side): push feat/d011-operational-runtime-corrections
(seven commits) and feat/d011-llamacpp-integration (this session) from the
bundles; require hosted Foundation CI green + the beta-overlay-rehearsal
workflow green before merge; hosted CI runs the full browser suite.
PR #26 (LUMI-CPU-OPTIM-001, ac55137) remains untouched - never modified,
never duplicated. Deployment gates unchanged: no paid infrastructure, no
live payments, no unauthorized datasets, no shared-VPS model deployment,
no premature deployment.

### Independent research: LUMI-CPU-OPTIM-001 completed
Run 46463724166 at fab06bc succeeded: Qwen3-4B publisher Q4_K_M, 21/24 exact (87.5%), mean 1.631s generation, 1.423s first visible content, 4.446 GiB peak server RSS, 13.645 tokens/s mean decoding. Nine plain probes and benchmark prompt tokenization matched; protected endpoints required authentication. Evidence, scripts and SHA256SUMS preserved. Not a controlled precision-only comparison or production qualification. No shared VPS deployment.

### Independent research: LUMI-ADAPT-002 preregistered
Two-seed original synthetic multitask LoRA experiment on pinned Qwen3-0.6B,
48/16/24 rows, 96 fixed steps per seed. Grounding, arithmetic, source selection
and explicit integrity classification; pre/post legacy public benchmark and
per-case forgetting checks. No confidential evaluation contents used, no
production qualification, no paid GPU. Actual results pending hosted execution.

### Independent research: LUMI-ADAPT-002 first verified result
Seed 20261202 hosted execution succeeded (96 steps, 112 changed tensors).
Synthetic strict accuracy 11/24 -> 13/24; prior public benchmark 5/24 ->
7/24, no lost correct IDs. Validation loss worsened 1.25604 -> 2.37142,
so the fixed two-seed favorable-signal gate cannot pass. Numerical and
grounded-answer weaknesses persist. Raw evidence and diagnostics preserved;
seed 20261201 pending. No model promotion, no deployment. Main dd3488c
post-merge Foundation CI 46573948288 and rehearsal 46573948382 passed.

### LUMI-ADAPT-002 final verification
Both seeds completed successfully in hosted workflow 46574180217. Seed 20261201 new 11/24 -> 11/24, legacy 5/24 -> 10/24; validation loss 1.25604 -> 2.63470. Two-seed preregistered acceptance gate failed; preserved both raw results and verification. No qualification or deployment.

### LUMI-TOOL-001 final result
Run 46578729404 passed execution. Direct 8/24 strict exact; assisted 19/24,
answerable 0/16 -> 11/16, missing 8/8 in both. Four assisted answerable
refusals and one wrong verified calculation (discount added). Pre-registered
gate FAILED. Evidence independently recomputed and preserved in PR #28.
Next: semantic operation verification on a new preregistered suite, not
retuning the frozen benchmark. Main 06485a4 post-merge CI and rehearsal
passed. Runtime recovery bundle remains blocking.

## DIRECTIVE 012 — INTELLIGENCE IMPROVEMENT AND CONTROLLED BETA READINESS session (2026-12-01)

Branch feat/d012-intelligence-improvement, stacked ON the preserved
recovery history: canonical main 2f4fd5d (PR #28 merged) MERGED into
feat/d011-llamacpp-integration (e1ca4f2, which carries the seven
recovery commits 4b15d2e..b866ac2). Merge commit bc46a98; both doc
conflicts (CHECKPOINT.md, EXECUTION_BACKLOG.md) resolved by UNION —
no history rewritten, no commit dropped. Verified ancestors of the
branch tip: 68d0dac, 4b15d2e, e1ca4f2, 2f4fd5d.

* Recovery verification (Task 1, verify-only): the v2 integration
  bundle verifies (`git bundle verify`, complete history, sha1);
  e1ca4f2 confirmed to contain the genuine llama.cpp runtime
  (LlamaCppEngine), the operational journey evidence
  (deploy/staging_journey/20261201T014402Z), HELDOUT-RUN-002 (gate NOT
  granted, preserved) and LLAMACPP-PERF-001 measurements — all intact;
  the seven-commit branch and e1ca4f2 remain OUTSTANDING against
  canonical main (neither is an ancestor of 2f4fd5d); local repo venv
  recreated with the pinned stack after the snapshot lost it.

* Task 3 COMPLETE (deterministic layer + preregistered suite, hosted
  run pending): `src/lightworld_ai/routing/math_planning.py` —
  structured semantic plan protocol (8 named operation classes with
  class-implied direction), strict fail-closed parsing, operand
  sanctioning (question numbers / prior results / class-justified
  constants), semantic verification against preregistered per-case
  skeletons, execution through the UNCHANGED dual-method verified
  calculator, and the DIRECTIVE 012 six-way outcome classification
  (correct mathematical interpretation / correct arithmetic execution /
  unit conversion / percentage operations / missing-information
  refusal / incorrect-but-arithmetically-verified). The LUMI-TOOL-001
  failure mode (discount ADDED, arithmetically verified) is now caught,
  named and pinned by tests. LUMI-MATH-001 suite preregistered FROZEN
  before any hosted run (research/lumi_math/v1/: PREREGISTRATION.md,
  30 original cases, fail-closed bridge, hosted runner with verified
  GGUF/runtime digests + tokenizer probes, frozen gate G1/G2/G3,
  workflow lumi-math-001.yml). All 24 answerable cases proven
  reachable end-to-end offline; gate simulations pass/fail honestly.
  LUMI-TOOL-001 evidence untouched (byte-for-byte).

* Task 4 COMPLETE: `src/lightworld_ai/lumiguard.py` — four named
  protection classes layered on the UNCHANGED citation guard:
  fabricated statistics (numbers absent from all evidence; verified
  calculator results sanctioned), unsupported factual claims
  (claim-granularity key-term support), misleading citations
  (support-direction: zero-overlap stuffed citations named), prompt
  injection screening of retrieved chunks (documents-injection
  detector). Wired additively into the chat integrity gate; violation
  classes reported individually; deterministic-provider answers pass
  by construction.

* CORS correction COMPLETE: CORSMiddleware registered LAST (outermost)
  — preflights no longer rate-limited, 429/beta refusals now carry
  CORS headers, allow_credentials explicitly False. Six regression
  tests pin the corrected behavior (exhausted-limiter preflight,
  rate-limited CORS headers, no wildcard leak, no credentials).

* Accessibility corrections COMPLETE: aria-busy + role=status
  aria-live=polite labelled loading regions on the D011 workspace
  surfaces (CodeWorkspace projects/files, ResearchWorkspace sessions/
  discovery, FeedbackPanel submissions); frontend tsc + eslint clean.

* Task 5 COMPLETE: retrieve_with_evidence screens retrieved chunks for
  injection payloads and RetrievalEvidence carries injection_findings
  + injection_flagged_sources (advisory, never laundered).

* Task 7 COMPLETE (readiness gate): research/corpus_readiness.py —
  fail-closed composition: dataset training use grant, source TRAINING
  authorization (re-verified), approved human content review for real
  sources, artifact-hash recomputation from the stored manifest,
  native-speaker-reviewed items in provenance. Today's state assesses
  NOT READY with named reasons; ready only when every requirement
  holds; capability_claimed hardcoded False.

* Local verification at close: ruff clean, mypy clean on touched
  files, full offline suites green (planning 36, suite protocol 41,
  lumiguard 18, CORS 6, readiness 7, knowledge-advanced 40 incl. 2
  new; chat/citation/stream suites re-run green after each wiring).
  Full-suite re-run recorded in the backlog before bundling.

No hosted model run was executed in this sandbox (no credentials, no
GPU): LUMI-MATH-001 executes via the hosted workflow after ChatGPT
pushes the branch. No deployment, no paid infrastructure, no
unauthorized datasets; held-out confidentiality preserved; failed/
negative evidence preserved everywhere.

### Independent D012 recovery review — publication candidate
Actual consolidated bundle received, verified, and original history kept
privately. A separate sanitized replay preserves the seven recovery
commits, replays eleven later commits with confidential investigation
redacted, and adds independent review corrections. See
research/D012_INDEPENDENT_RECOVERY_REVIEW.md under docs. Qualification
aggregate totals recomputed 4/14 and 8/14; both failed. Corrected missing
PUT CORS and proposed native Escape handling with regressions. Frozen
LUMI-MATH-001 remains unchanged; separate closure diagnostic detects
wrong verified answers missed by its original counter. Candidate not yet
published; full hosted checks outstanding. No deployment.

### Independent Directive 012 recovery preflight
Main 2f4fd5d post-merge Foundation CI 46618492125 and staging rehearsal
46618492052 passed. Consolidated branch a80fcb6 is not remote; actual
bundle unavailable. Added a read-only, non-publishing bundle verifier
and six disposable Git fixture tests; all six passed including detection
of a fake token removed in subsequent history. The actual package has
not been inspected. Manual review, full commit authentication and hosted
verification still required. No production changes.

### Reviewed D012 publication transfer — 2026-12-01
Uploaded reviewed bundle checksum verified on the authorized VPS; strict Git
fsck passed, original seven recovery commits preserved. Candidate d35e04d
merged with canonical 239c14e (additive checkpoint/backlog conflicts only).
Incremental history screen covered 124 blobs/commits, 2,177,740 bytes with
no heuristic findings (not a certification). Frozen math suite unchanged.
Pre-merge hosted beta and staging rehearsals enabled on the reviewed branch;
beta resource checks use the complete overlay, restore verifies a disposable
document proof file, SQL restore fails on errors, teardown runs on failure.
Mandatory CI floors raised to 15 PostgreSQL and 13 browser cases. Hosted
execution and independent qualification remain pending; no VPS deployment.

### D012 hosted verification and mathematical result
Exact integration head 72135a3: Foundation CI PR 46709907853 passed
1106 SQLite (8 skipped), 29 genuine AI, 15 PostgreSQL, 13 browser, 43
research test executions; staging 46709895057 passed. Beta rehearsal
46709895105 reached HTTPS, fresh migrations, resource limits and
unpublished ports, but stopped at uninvited registration HTTP 422.
Fixture used .invalid email domains rejected by EmailStr; replaced
fixture domains with example.com (the existing unit fixture convention),
paced requests to the real proxy limit, preserved refusal expectations.
Renewed hosted verification required. LUMI-MATH-001 executed in
46709895103: 4/24 direct and assisted, 6/6 vs 0/6 honest missing-info
refusal, 3 wrong verified arithmetic results; frozen and independent
gates failed. Independently recomputed all raw tool outcomes, hashes,
and scores; preserve evidence under docs/research/evidence/LUMI-MATH-001.
No retuning or production qualification. Next math improvement requires
a new preregistered suite with explicit input roles, separate refusal
evaluation, and no per-case oracle skeleton in a deployable verifier.

### Beta admission success; backup-path correction
At c8800e7 the renewed Foundation CI 46733380314 and staging 46733362410
passed. Beta rehearsal 46733362659 passed the complete invitation-only,
consent, authorization, revocation and administrator journey over TLS.
Restore failed at mkdir in Docker-created deploy/backups (permission
denied), before any restore. Move only hosted rehearsal backup files to
private RUNNER_TEMP; single document gzip layer, validate archive contents,
explicit Bash pipefail. No deployment or production data touched.
Renewed checks required before merge. D013 research proceeds independently.

### Follow-on operator recovery tools
Beta-overlay run 46737028377 at 7277a8d passed. Separate follow-on branch
hardening/d012-operator-recovery replaces implicit staging backup/restore
with explicit project-bound, quiesced backup and fresh scratch-only
restore; strict v2 manifest and document inventory, no database drops.
13 local synthetic safety tests passed. Hosted script rehearsal added.
Old rollback command did not actually select the previous image; now
refuses until immutable release pair/compatibility and rollback rehearsal
exist. No live operations executed. D013 implementation remains separate.

### Consolidated integration merged; operator recovery correction
PR #30 merged at 867703b after all required hosted checks passed
(Foundation 46737041490 and 46737028209, staging 46737028245, beta
46737028377). PR #31 retargeted to main. Its first hosted run failed
on Ruff B023/RUF005 and unsupported Compose run --no-build. Corrected
both, require an inspected prebuilt local API image ID, bind the backup
to that image ID and refuse a different restore image. Scratch rehearsal
tags the exact source image for the separate project. Fifteen offline
safety tests passed. Renewed hosted checks pending. No live operations.

### Operator recovery: genuine hosted execution passed
At b3fc4b1, hosted operator rehearsal 46755916516 passed end to end:
quiesced backup, separate fresh PostgreSQL restoration, restored document
digests, unchanged source proof and refusal to reuse the scratch project.
Foundation CI 46755916553 and 46755928751 failed two legacy structural
tests which expected checksum commands in the old shell wrappers and the
original runbook maxim. Updated the structural test to verify the actual
Python-wrapper delegation and hosted rehearsal; retained the explicit
restored-backup requirement in the runbook. No behavior or acceptance
gate weakened. Fifteen operator tests and both updated structural checks
passed locally; full hosted recheck required before merge.
Canonical main 867703b passed post-merge Foundation 46755655648,
staging 46755655680 and beta 46755655623. D013 starts from main, separate
from operator recovery PR #31. No live operations.

### Directive 013 checkpoint: session recovery and evidence-grounded reasoning
Fresh-session recovery on feat/d013-ghana-intelligence: local D013 commits
(Task 1 acquisition register 9f1ec90 lineage, Task 7 qualification
reconciliation) rebased onto canonical main dd169f4 after PR #31 merged; no
integration PR filed and no shared-branch history rewritten. Completed and
pushed: evidence-grounded reasoning layer for Task 2 — effective-date
extraction, supersession marking (advisory only), currency horizon with
fail-closed refusal for explicitly dated values beyond 10 years before the
source refresh date, passage selection with recorded rejections, multi-
document synthesis, missing-information detection and named-reason safe
refusal; acronym-aware coverage for VAT/GRA/GSS/NIA/SSNIT. Existing
conflict detection corrected so quoted date components cannot mask genuine
numeric divergence and percent-word spelling cannot create phantom
divergence (strictly more conservative, no gate weakened). Evidence:
23 new regressions, full backend suite 1,174 passed / 23 skipped, 13
browser E2E passed, ruff and mypy clean. All prior research evidence
(LUMI-MATH-001 4/24, HELDOUT-RUN-001 4/14, HELDOUT-RUN-002 8/14, all
failed experiments) retained untouched. No model qualification, no
production deployment, no permission dispatch, no live operations.

### Directive 013 checkpoint: LUMI-EVID-001 measured evaluation complete
Preregistered 11-scenario evaluation of the evidence-grounded reasoning
layer executed end-to-end through the real retrieval pipeline. First
measurement honestly recorded 10/11 and exposed a genuine defect: a
question sharing only repeated template vocabulary with the passages
("fictional" in every fixture chunk) cleared the relevance threshold and
was declared answerable. Corrected with a corpus-adaptive discriminative-
term relevance measure (identical principle to the conflict detector's
template filter; conservative, no preregistration edited, no gate
weakened). Second measurement 11/11. Evidence (both runs, preregistered
cases, SHA256SUMS, environment) committed under
docs/research/evidence/LUMI-EVID-001/. 27 unit regressions in
tests/test_evidence_reasoning_d013.py; full backend suite 1,178 passed /
23 skipped; ruff and mypy clean. All prior research evidence retained
untouched. No model qualification claim, no production deployment, no
permission dispatch, no live operations.

### Immutable release identity and retention planning
PR #31 merged at dd169f4; exact-head Foundation CI 46830796745 /
46830787464 passed, with prior genuine recovery rehearsal 46755916516.
New independent branch hardening/immutable-release-manifest implements
strict content-addressed staging image-pair records, exact image
inspection, no-build overlays, schema/configuration switch refusal, and
two-release planning that protects shared and referenced images.
18 offline tests passed. Hosted same-source distinct-image-pair
switch/rollback drill prepared; not cross-source compatibility or
deployment authorization. No retention deletion or live rollback.

### Hosted immutable release image-switch evidence
At 2ba5bf0, immutable release rehearsal 46835226473 completed
successfully. Two distinct local image pairs built from the same source
were switched previous -> current -> previous with exact runtime image
identity, database schema, health and persistent data checks. This is
same-source rollback mechanics, not actual cross-version compatibility.
Foundation runs 46835235264 and 46835226049 failed only three lint
findings (import spacing and unused E402 suppressions); corrected them.
18 release tests and 15 operator recovery tests passed locally.
Main dd169f4 post-merge Foundation 46834900167, staging 46834900328,
beta 46834900247 and operator recovery 46834900283 all passed.
No live deployment or cleanup; independent D013 research continues.
### Directive 013 corrections checkpoint: mandatory review corrections complete
The independent review of the four D013 commits (through b1f888d) directed
ten mandatory corrections; all ten are implemented, tested and pushed on
feat/d013-ghana-intelligence after safely merging canonical main 40ab387
(PR #32 release-manifest hardening; no published history rewritten):

1. Evidence-gate integrated into the REAL /api/v1/chat answering
   pipeline — refused turns stream platform-authored safe refusals
   (named reason, chat.evidence_refusal audit event, evidence SSE frame);
   answerable turns generate from SELECTED current passages only; the
   citation guard and LumiGuard screen validate against exactly the
   selected provider context (1fb480d).
2. The answerability fallback returning all retrieved chunk ids on an
   empty selection is REMOVED — an empty valid selection refuses.
3. Missing information is judged against the CURRENT evidence (superseded
   and currency-stale passages never satisfy an information need).
4. Supersession detection requires instrument identity (>=2 instrument-
   specific shared terms AND explicit supersession/repeal language or the
   same instrument-title family) and in-force effective dates; future
   dates supersede nothing.
5. Adversarial regressions: future effective dates, unrelated numbers,
   overlapping-but-unrelated entities, stale sources, false-refusal
   guards.
6. Qualification reconciliation hardened against fractional, negative,
   non-finite, missing and wrongly typed counts and malformed gate
   decisions; malformed records fail closed (9a6449e).
7. Acquisition-register status totals mechanically reconciled (25 = 16
   blocked + 4 non-commercial + 4 requires-approval + 1 authorized);
   verbatim publisher quotations separated from researcher paraphrases
   (quote_kind + researcher_note) (fc8d330).
8. WaxalNLP downgraded authorized -> blocked-pending-rights: dataset-
   level dual license does not establish per-subset redistribution and
   derivative-work terms; exact revision + subset licenses must be pinned
   before any use.
9. LUMI-EVID-001 records preserved; run 2 honestly described as a
   successful REGRESSION RERUN after correction, not a fresh independent
   qualification result; a post-correction regression rerun (11/11) is
   retained.
10. LUMI-EVID-002 frozen for INDEPENDENT measurement: 10 preregistered
    scenarios (pipeline + decision modes), digest-pinned and enforced by
    freeze-guard tests; the runner machinery was verified with a separate
    labelled smoke file (2/2) that is not a measurement (9c9465c).

The frozen LUMI-EVID-001 suite regression-reran 11/11 under the fully
corrected layer. Evidence in this increment: 34 evidence-reasoning
tests, 30 reconciliation tests, 15 register tests, 3 freeze-guard
tests; full local backend suite 1,203 passed / 23 skipped; ruff and
mypy clean.

HOSTED-COMPUTE BLOCKER (recorded, not bypassed): GitHub Actions is
currently reported DISABLED on the repository account. Hosted CI
( Foundation runs) cannot be triggered; per the directive this is
recorded as a blocker and work continues with available LOCAL
development and testing only. No account restrictions are bypassed, no
paid services are activated, and hosted verification of new commits is
deferred until Actions access is restored by the repository owner.

ChatGPT's LUMI-NATIVE-001 from-scratch model programme is NOT
duplicated; Lightworld work here remains focused on authorized Ghanaian
knowledge, multilingual intelligence, specialized adaptation and
reliable reasoning. No model qualification claim, no production
deployment, no permission dispatch, no live operations.

### Directive 013 continuation checkpoint: tasks 3-9 complete
Second-session continuation on feat/d013-ghana-intelligence (after
safely merging canonical main 40ab387): all ten mandatory review
corrections were implemented and pushed first (see the earlier
checkpoint section), then the remaining directive tasks were executed
in the implement-test-evidence-commit-push loop:

* Task 3 (LumiLingua): FLORES+ coverage verified from the primary card
  (Twi: Akuapem+Asante; Ewe: present; Ga/Fante/Dagbani: absent) with
  the verbatim rows recorded; conservative code-switching detection
  (>=2 unambiguous same-language markers, ɛ/ɔ letter evidence;
  explicitly a routing signal, never a fluency claim).
* Task 4: rights-cleared corpus preparation plan — machine-checked,
  includes ONLY the rights-authorized register components with revision
  pins and binding conditions, excludes every other candidate by name;
  training_schedulable=False with honest blockers.
* Task 5: LUMI-MATH-002 frozen BEFORE any hosted execution — 30 new
  original cases, gold-free operand-role verifier (the
  discount-added failure now caught from the question's own
  vocabulary), four frozen gates. Execution blocked on hosted compute;
  freeze enforced by digest-pinned tests.
* Task 6: two new LumiGuard classes (privacy leakage, unauthorized
  directive advice) + the integrated adversarial evaluation measured
  12/12 caught / 8/8 retained (FN 0, FP 0). One genuine bug exposed by
  the evaluation was fixed (substring value-word matching).
* Task 7: heldout run readiness preflight — the sealed contract, gate
  constants and record reconciliation all hold; the hosted blocker is
  recorded as data.
* Task 8: three genuine deterministic agent tools and the
  deployment-wide honest capability inventory wired into the
  /capabilities endpoint — interfaces are never presented as
  executing capabilities.
* Task 9: inference research record with measured facts only, labelled
  projections, and a rights-verified candidate register; no evaluation
  claims (hosted compute blocked).

Evidence this session: full local backend suite green across all
chunks (exit 0 on every chunk; ~1,240 tests incl. the new suites);
ruff and mypy clean on all touched files. LUMI-MATH-002 and
LUMI-EVID-002 remain unmeasured (frozen for independent measurement);
LUMIGUARD-EVAL-001 is measured and recorded with digests.

HOSTED-COMPUTE BLOCKER (unchanged, recorded): GitHub Actions disabled on
the repository account — no hosted CI/evaluations run; local
development and testing only; no account restriction bypassed, no paid
services activated. ChatGPT's LUMI-NATIVE-001 from-scratch programme is
not duplicated. No model qualification claim, no production deployment,
no permission dispatch, no live operations.
