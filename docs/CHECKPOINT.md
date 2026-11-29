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
