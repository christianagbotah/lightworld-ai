# Execution backlog

Status: [x] done; [ ] open. Work in priority order, continue unblocked tasks within each active session, record evidence in CHECKPOINT.md. Separate research, product and deployment gates.

## P0 — Foundation (DIRECTIVE 003 corrections applied 2026-11-29)
- [x] Define project mission, preliminary architecture and execution workflow.
- [x] Establish source permission contract with fail-closed tests.
- [x] Establish pinned dependencies, reproducible dev environment, CI for backend/frontend, lint, typecheck, migration and dependency/security scans. (Evidence: 2026-11-29 - requirements.txt pins audited clean by pip-audit; CI workflow extended with real-PostgreSQL service; ruff+mypy gates; see docs/DEPENDENCIES.md)
- [x] Define threat model, ADRs, model/data license policy, cost controls, privacy and retention plan. (Evidence: docs/THREAT_MODEL.md, docs/ADR/0001-0002, docs/SYNTHETIC_FIXTURES.md; license policy remains the fail-closed source contract; privacy/retention noted as open P3 items)
- [x] Implement FastAPI health/readiness, config validation, structured errors, request IDs, test fixtures; PostgreSQL schema and migrations. (Evidence: alembic 0001_initial + integration tests; 55 pytest green)
- [x] Build accessible responsive web shell: chat, history, settings, source panel, onboarding, mobile layout and empty/error states. (Evidence: frontend/ Next.js 15, tsc/eslint clean; SSE chat with citations; E2E contract test)

## P1 — Ghana knowledge and research
- [ ] Register candidate official sources: GSS, BoG, GRA, Parliament, GES, NaCCA, Ministry of Finance, GHS, MoFA, GPHA, GhanaNLP; verify exact URLs, access and permitted uses. [PARTIAL 2026-11-29 (DIRECTIVE 005-3): docs/GHANA_SOURCE_REGISTRY.md live with all 11 candidate publishers and URLs verified against public web results; review workflow documented; nothing ingested or approved yet.]
- [ ] Build source review/admin workflow, licenses and separate retrieval/training rights. [PARTIAL 2026-11-29: admin register/approve/deny workflow live with the canonical fail-closed contract and audit events; formal review board process pending.]
- [ ] Implement import adapters, checksums, provenance, dated versions, deduplication, parsing, quarantine and scheduled refresh design. [DIRECTIVE 005-3 COMPLETE 2026-11-29: ingestion pipeline live - document parsing (text/markdown/html), deterministic chunking, exact+shingle duplicate detection, quarantine (never indexed), monotonic content versioning, immutable provenance events, freshness tracking; admin ingestion API; migration 0006 green on real PostgreSQL in CI. Scheduled refresh orchestration remains (design documented).]
- [ ] Implement lexical/vector retrieval, hybrid ranking, grounded generation, citation validation, source freshness and abstention. [PARTIAL 2026-11-29: hybrid lexical+hashing-vector retrieval, grounded generation with citations, abstention and synthetic labels implemented and tested on synthetic fixtures; real embeddings + pgvector + freshness decay remain.] [DIRECTIVE 005-3 2026-11-29: embedding provider abstraction live with fail-closed external gates (deterministic hashing default, OpenAI-compatible embeddings require full config + independent verification); freshness labels surfaced on sources and citations; retrieval wired through app.state.embedding_provider.]
- [ ] Build synthetic fixtures only until source permissions verified; create reviewed benchmark covering Ghana facts, laws, economic calculations, local context, dialects and safety. [FIRST HALF DONE 2026-11-29: labelled synthetic fixture set with permission enforcement; P1-005 evaluation harness v1 (ghana-synthetic-v1) now live measuring grounding/citation/abstention/determinism with persisted runs; the reviewed Ghana-facts benchmark itself remains until verified sources.] [P1-B DONE 2026-11-29: LumiBench-GH modular benchmark framework live across all 19 required domains with versioned/provenance-tracked items, review workflow, deterministic scoring and per-domain metrics; synthetic vs verified strictly separated; verified questions honestly refused until a verified source is approved; no fabricated authoritative answers and no claimed expert validation; see docs/LUMIBENCH.md.]
- [ ] Evaluate corpus coverage across all sectors: education, agriculture, health, finance, tax, law, public administration, logistics/customs, construction, engineering, energy, mining, culture, religion, tourism, employment, real estate, commerce and telecoms.

## P2 — Model research and training
- [ ] Compare candidate commercially usable open-weight 4B–8B models; verify licenses, memory requirements, quality, throughput and costs. [CONSOLIDATED 2026-11-29 (DIRECTIVE 004-F): the independent research shortlist and rights screening (PR #3 / research/lumi_lab/v1) are preserved verbatim in-repo with their own tests still green; the executed smoke result is ingested into the central model registry as a verified negative held-out result; the comparison itself remains pending real evaluation.]
- [ ] Create model registry and reproducible training/evaluation manifests; immutable dataset hashes, train/validation/test separation, contamination checks. [PARTIAL 2026-11-29: model registry (weights-source provenance; refuses unevidenced 'lightworld-trained' claims), experiment manifests pinning dataset version + config + seed, immutable dataset hashes, and persisted evaluation runs with promotion gates; dataset splits and contamination checks remain.] [P1-A COMPLETE 2026-11-29: evaluation runs bound to exact model id + immutable artifact hash + version + dataset id/version/hash + benchmark version + execution config; cross-model and stale-artifact promotion refused; research-stage approval separate from production promotion; synthetic-only evidence can never qualify for production; accepted AND rejected decisions persisted; model/dataset lifecycle auditing.] [P1-C PREPARED 2026-11-29: reproducible provider-independent training infrastructure (LoRA/QLoRA configs, memory estimation, checkpoints, model cards, quantization export, plan CLI) - explicitly NOT activated; no GPU usage and no training performed; see docs/TRAINING_INFRASTRUCTURE.md.]
- [ ] Benchmark baseline on held-out Ghana tasks, multilingual English/Twi/Ewe/Ga, general reasoning, code and safety; use human reviewers and report uncertainty.
- [ ] Curate rights-cleared training data, document quality and representativeness, native-speaker review and dataset cards.
- [ ] Prototype adapter training on approved GPU budget or available local hardware; record metrics, actual resource usage and artifacts.
- [ ] Compare base vs adaptation; promote only with predefined accuracy, citation, safety, regression and latency thresholds; add rollback. [PARTIAL 2026-11-29: promotion gate mechanism live (grounded/citation/abstention/determinism thresholds, fail-closed, persisted decisions with reasons); base-vs-adaptation comparison, safety/regression/latency gates and rollback remain.] [UPDATED 2026-11-29: bound evaluation-run comparison utility live (training/compare.py, refuses cross-benchmark deltas); research vs production stages separated with stricter production gates.] [DIRECTIVE 004-A/004-B COMPLETE 2026-11-29: evaluation runs bind to RUNTIME-ATTESTED identity (identity + implementation hash + tokenizer) matched against the model record before anything executes - a deterministic run can never be attributed to unrelated weights; benchmark content hashes + scopes recorded on every run; production promotion flag-disabled fail-closed until genuine weights are independently evaluated on verified held-out benchmarks, requires verified-only scope + verified dataset + typed verified-subset metrics, dataset version/hash/status/rights re-checked at decision time, invalid attempts never mutate a legitimate model's status; see ADR 0003.]
- [ ] Research additional Ghanaian languages, speech and eventual independent tokenizer/pretraining.

## P3 — Commercial chat and platform
- [ ] Implement provider-independent streaming chat gateway with deterministic fake provider, open-weight adapter, cancellation, budgets and observability. [PARTIAL 2026-11-29: streaming SSE gateway + deterministic provider + per-user rate limit shipped and tested; open-weight adapter, budgets and metrics remain.] [DIRECTIVE 005-4 2026-11-29: local open-weight inference gateway live (configurable endpoint, live served-model verification, attestation bound to the model registry, fail-closed opt-in); usage metering + plan quotas shipped as budgets for chat; observability metrics remain.] [DIRECTIVE 004-C/004-D COMPLETE 2026-11-29: fail-closed streaming answer integrity - deltas explicitly provisional, citation guard validates full terminal content before finalization (evidence support + citations + bounded output + delta/final consistency), rejected drafts replaced with server-generated withheld-answer notices and audited, clean abstentions preserved; completion flag set immediately after the DB commit (no duplicate interrupted markers on disconnect-after-commit); real-PostgreSQL cancellation/concurrency/persistence regressions live; see ADR 0003.]
- [ ] Auth, account recovery, tenant isolation, conversation CRUD, export/delete, document uploads, malware and prompt injection defenses. [DIRECTIVE 005-5 2026-11-29: profile management (display name, password change with re-auth) and enumeration-proof account recovery (one-shot expiring hash-stored tokens) live with tests; export/delete of user data, document uploads and malware defenses remain.] [CORRECTED 2026-11-29 (P0-A): platform administrators strictly separated from tenant owners and ordinary users; public registration never grants platform administration; explicit audited provisioning path; global source approval/research/audit restricted to platform personnel; tenant admins restricted to own-tenant records; reviewer identity derived from authenticated principal; 30+ negative multi-tenant/unauthorized tests.] [P0-C: citation/grounding integrity guard + prompt-injection resistance tests live.]
- [ ] Admin portal for source/model approval, users, usage, quotas, evaluation and audit logs. [PARTIAL 2026-11-29: source approval admin API + audit trail live; UI portal, users/usage/quotas, evaluation views remain.] [DIRECTIVE 005-5 2026-11-29: GET /admin/metrics live (aggregate users/tenants/sessions/messages/sources/subscriptions/ingestion/usage-24h, platform-admin only); admin UI portal remains.]
- [ ] Hubtel test-mode billing, subscriptions, verified/idempotent webhooks, ledger, credits, cancellation and refunds; cost-based limits. [DIRECTIVE 005-5 2026-11-29: plan catalog + subscriptions live (offline-sandbox-labelled activation, cancel, audited); usage metering + plan quotas enforced before chat (429); payment provider abstraction with the genuine Hubtel SANDBOX interface behind fail-closed gates (enable flag + credentials + HMAC webhook verification) but NOT activated (no credentials available - sandbox config documented); production Hubtel integration, verified webhook-driven activation, ledger, credits and refunds remain.]
- [ ] Accessibility, mobile responsiveness, local currency, low-bandwidth behavior and user feedback.
- [ ] End-to-end tests, load tests, security review, backup/restore, deployment and rollback runbooks. [PARTIAL 2026-11-29 (DIRECTIVE 004-E): genuine browser-to-FastAPI E2E live (real uvicorn subprocess + real Chromium via Playwright over loopback HTTP, full register/login/session/SSE-chat journey incl. provisional-delta and replaced-event contracts); strict release verification mode (VERIFY_STRICT=1: skipped mandatory gates fail); frontend dependency audit (bun audit) added and two HIGH PostCSS advisories fixed via postcss 8.5.34 resolution; load tests, security review, backup/restore and runbooks remain.] [DIRECTIVE 005-2 2026-11-29: genuine RENDERED Next.js UI E2E added and green in hosted CI (5 tests: registration, onboarding, login error+success, streaming with visible unverified-draft badge, validated grounded answer, citations, reload through sidebar, Stop-interruption leaving an explicitly unverified partial); CI requires all 8 browser tests executed.]

## P4 — Productivity and multimodal
- [ ] Document and spreadsheet analysis, downloadable reports, citations and sandboxed computation.
- [ ] Coding workspace, isolated execution, GitHub integration with least privilege and approved external actions.
- [ ] Speech recognition and synthesis, local language evaluation, voice UX and privacy controls.
- [ ] Image and video adapters, rights checks, safety policies, quotas and separate cost accounting.
- [ ] Agent permissions, approval gates, auditability and untrusted-content isolation.
- [ ] Native mobile/desktop clients, developer API keys, docs, SDKs and integration pilots with Lightworld products.

## P5 — Release and expansion
- [ ] Stage on explicitly authorized infrastructure, load/availability tests, security and Ghana data protection review.
- [ ] Pilot with sector experts and users; define quality targets, support and incident response.
- [ ] Verified release, monitoring, rollback, restore drills, business unit economics and expansion.
- [ ] Independent foundation-model research and compute/funding feasibility study.

---

## DIRECTIVE 006 progress (2026-11-29, branch feat/p2-commercial-release, PR #6)

### Task 1 — Complete commercial application [LARGELY COMPLETE]
- [x] Payment transaction lifecycle (pending/confirmed/failed/expired/cancelled/refunded) with append-only status history and fail-closed transition enforcement. (Evidence: PaymentTransactionModel + tests/test_commerce_d006.py)
- [x] Settlement-gated entitlement activation: paid subscriptions stay PENDING until independently verified settlement (webhook HMAC or sandbox-ledger channel; production refuses); unconfirmed payments can never lift a quota. (Evidence: active_subscription requires entitlement_activated_at; amount-mismatch evidence refused; tests)
- [x] Payment idempotency (tenant-scoped keys, replay returns the original transaction, no double charge) and reconciliation sweep (stale checkouts expire, pending subscriptions abandoned). (Evidence: uq_paytxn_tenant_idempotency; reconcile_pending_transactions tests)
- [x] HMAC-verified payment webhook (forged callbacks refused + audited) and sandbox settlement confirmation (dev/staging only; production 503 until the Hubtel contract is verified). (Evidence: routes_billing /webhook, /checkout/{ref}/confirm tests)
- [x] Session revocation after password changes: credential-epoch tokens (ver claim) reject every session minted before a credential change, direct or through recovery; outstanding reset tokens invalidated. (Evidence: deps.get_current_user + tests)
- [x] Login and password-recovery abuse prevention: sliding-window failure throttles with escalating lockout + Retry-After (per identity AND per IP for login; per IP for recovery with every admitted request counted). (Evidence: FailureThrottle + tests)
- [x] Configurable secure email delivery: ConsoleMailer default (transmits nothing), SMTPMailer built only with full config + operator verification flag; recovery gate = verified SMTP or explicit dev; production SMTP without verification fails startup validation. (Evidence: mailer.py + tests)
- [x] Administrative billing dashboards: /admin/billing/summary (status counts, settled/refunded GHS, entitlements by plan) + /admin/billing/transactions global ledger, platform-admin only; sandbox amounts always flagged simulated. (Evidence: routes_admin + tests)
- [x] Professional subscription management UI, account profile + security settings UI, complete password recovery UI, cedi (₵) formatting throughout user-facing surfaces. (Evidence: BillingPanel, AccountPanel, RecoveryDialog, formatCedi; tsc/eslint/build green)
- [ ] Live Hubtel integration remains blocked by design until the official contract is verified and credentials authorized (PR #5 guard preserved verbatim).

### Task 2 — Document intelligence [COMPLETE]
- [x] Uploads + analysis for PDF, Word, Excel, CSV, plain text, images with real parsing (pypdf/python-docx/openpyxl/csv) and honest metadata-only images (no OCR claimed). (Evidence: documents/parsers.py + tests/test_documents.py round-trips)
- [x] Secure tenant-isolated content-addressed storage (traversal-proof, size-limited before write), extension+magic-byte validation, file-type lying refused. (Evidence: documents/storage.py + validation tests)
- [x] Malware scanning interfaces: honest NoneScanner (reports no verdict, never clean) + real ClamAV TCP INSTREAM implementation; configured-but-unreachable scanner QUARANTINES (fail-closed); flagged uploads contained and unreadable. (Evidence: validation.py + fake-clamd protocol test)
- [x] Prompt-injection protection: high-signal detector families, zero-width/control-char neutralization, length caps, unconditional untrusted-content delimiters; findings surfaced via API. (Evidence: documents/injection.py + tests)
- [x] Deletion (record + blob) and immutable provenance (sha256, parser kind, scan verdict, injection findings, ingested_at). (Evidence: tests)

### Task 3 — AI workspace expansion [COMPLETE]
- [x] Eight independently modular Lumi workspaces (Chat, Documents, Research, Code, Vision, Studio, Voice, Agents) with availability COMPUTED from live state; unimplemented workspaces visibly labelled unavailable with concrete reasons - never simulated as working AI services. (Evidence: workspaces.py + routes + frontend WorkspacesPanel; anti-claim tests)
- [x] Lumi Documents UI (upload/list/protected-text viewer/deletion) wired to the Task 2 backend.

### Task 4 — Model inference and training integrity [COMPLETE]
- [x] Served-model-name verification can NEVER be mistaken for independent weights verification: EvidenceTier (served-name / operator-attested / independently-verified) on every claim, computed honesty warning, weights_independently_verified flag off by default and unreachable by a name check. (Evidence: gateway/runtime_manifest.py + verification_report tests)
- [x] Trusted runtime artifact verification + reproducible runtime manifests (canonical JSON, recomputable sha256, field-by-field comparison against operator-provided expected values). (Evidence: RuntimeManifest tests)
- [x] Tokenizer identity verification: live /v1/tokenizer probe when exposed (mismatch refuses to serve), honestly manifest-attested otherwise. (Evidence: HTTP fake-server tests)
- [x] Model-server authentication: live enforcement probe (anonymous request must be rejected AND credentialed accepted). (Evidence: tests)
- [x] Training integrity: validated TrainingManifest (artifact binding to registered model+dataset, bounded hyperparameters, resource limits within platform caps), dataset TRAINING permission re-check, EXPLICIT execution authorization (per-job block + platform flag, both off by default); refusals audited with machine-readable reasons; validated manifest + hash travel with the submitted job. (Evidence: research/training_manifest.py + updated route tests)
- [x] Production promotion restrictions preserved (production_promotion_enabled stays False; synthetic-only results can never qualify).

### Task 5 — Ghanaian language architecture [COMPLETE]
- [x] Modular registry: English (supported) + Twi, Ewe, Ga, Fante, Dagbani (corpus-pending, native names recorded) with per-capability status; register_language() extensibility that never grants capabilities. (Evidence: languages/registry.py + tests)
- [x] Language preferences (per-user primary + fallback, registry-validated) and multilingual conversation handling (honest instructions for corpus-pending languages; effective language persisted on messages; unverified-language responses audited). (Evidence: multilingual.py, chat integration + tests)
- [x] Language-specific evaluation contract: metrics ONLY from verified-origin items; structured not-evaluable verdicts for Ghanaian languages; cross-language metric transplants prohibited. (Evidence: evaluation.py + endpoint tests)
- [x] Speech recognition/synthesis interfaces declared with an honest NoSpeechProvider (nothing simulated). (Evidence: speech tests)
- [x] NO native-language accuracy results fabricated anywhere. (Enforced by the evaluation contract and tested.)

### Task 6 — Production infrastructure preparation [COMPLETE — staging rehearsal only]
- [x] Docker packaging (non-root, health-checked backend + frontend images, .dockerignore), staging compose stack with health-gated PostgreSQL. (Evidence: Dockerfile, Dockerfile.frontend, docker-compose.yml + artifact tests)
- [x] Staging configuration template covering every settings variable with fail-closed defaults documented. (Evidence: deploy/.env.staging.example + template-sync test)
- [x] Extended /ready per-subsystem checks (database, documents storage, scanner/email postures, weights evidence tier). (Evidence: routes_health + tests)
- [x] Deployment, backup (manifest-verified), restore, rollback, and monitoring scripts. (Evidence: scripts/*.sh + executable/artifact tests)
- [x] Global per-IP rate limiting layered under the chat limiter and auth throttles (429 + Retry-After, health exempt). (Evidence: middleware + tests)
- [x] Production readiness runbook with nine mandatory release gates and honest not-done section; production deployment remains blocked. (Evidence: docs/PRODUCTION_READINESS.md)
- [x] Hosted CI failure resolved: python-multipart added to pins (multipart uploads); pypdf upgraded 6.6.0 -> 6.21.4 and python-multipart pinned 0.0.31 for pip-audit cleanliness. (Evidence: commit 7f89f96)

---

## DIRECTIVE 007 progress (2026-11-30, branch feat/d007-integrated-capabilities)

### Task 1 — Consolidate engineering branches [COMPLETE]
- [x] PR #7 CI failure resolved on top of ChatGPT's preserved commit 284d8f4 (lint fix 12be630, hosted CI green; run 46291374976/46291368955). (Evidence: PR #7 merged after fix)
- [x] Document-safety corrections integrated into P2 (fast-forward a5b8528..12be630, no force-push, no commits discarded). (Evidence: push output)
- [x] Stacked P0, P1, P2 consolidated into canonical main via merge commit 912a033 (parents b94cf3b + 12be630); P0/P1/P2 pointers fast-forwarded to their verified descendants; PRs #2, #4, #5, #6, #7 all marked MERGED; PR #3 (Lumi Lab research) preserved OPEN as the independent research line. (Evidence: GitHub API pull states)
- [x] Combined main verified through complete hosted CI (Foundation CI runs on 912a033; a subsequent lxml CI break was fixed for every branch - see Task 2 notes).

### Task 2 — Complete document intelligence [COMPLETE]
- [x] Bounded parsing: ParseLimits on every parser (page/paragraph/row/total-text caps, honest truncation notes); ZIP-container pre-scan refuses compression-ratio bombs, entry-count floods and nested archives BEFORE any parser allocates. (Evidence: documents/parsers.py + tests/test_document_analysis_d007.py::TestBoundedParsing)
- [x] Parsing isolated to bounded pure functions (no shell/network/subprocess). (Evidence: module contract)
- [x] Orphaned blob reconciliation: platform-admin endpoint deletes ONLY unreferenced blobs under the tenant lock, keeps referenced blobs regardless of status, reports missing blobs, skips unknown tenant directories untouched; per-tenant audit events. (Evidence: documents/reconciliation.py + tests)
- [x] Document summaries, comparisons, extraction, question-answering INTERFACES: deterministic extractive summary, structural comparison (Jaccard + capped diff), structured extraction with column statistics, spreadsheet calculation analysis (cached values vs formula inventory with mismatch reporting), keyword lookup; model-powered QA refuses honestly (CapabilityUnavailable) and is never simulated. (Evidence: documents/analysis.py + routes + tests)
- [x] Tenant isolation and provenance maintained on every new surface. (Evidence: 404-isolation tests)

### Task 3 — Lumi Code [COMPLETE as workspace architecture]
- [x] Multi-file projects with bounded revision history (migration 0009), language detection (extension + heuristics), diff previews between revisions, git-style patch export. (Evidence: lumi_code/* + tests)
- [x] Static checks: real Python AST syntax validation; bracket-balance scanner ignoring strings/comments. (Evidence: tests)
- [x] Debugging/test-generation interfaces: deterministic Python test scaffolds from the AST; labelled JS heuristic; honest refusal for other languages. (Evidence: scaffolds.py + tests)
- [x] Sandboxed execution INTERFACE only: platform never runs tenant code in-process; external sandbox requires operator config AND verification (settings validation rejects unverified config); refuses 409 otherwise. (Evidence: execution.py + config validation test)
- [x] GitHub repository integration INTERFACE: credential-free READ-ONLY public metadata, disabled by default, no token storage, private repos impossible. (Evidence: github.py + tests)
- [x] Code generation/explanation refuse honestly until a code-capable model provider is wired. (Evidence: 409 tests)

### Task 4 — Lumi Research workflow [COMPLETE]
- [x] Research sessions and collections (migration 0010), tenant-scoped with audit. (Evidence: routes_research_flow + tests)
- [x] Source discovery adapters: REAL deterministic adapter over the approved source registry; external web discovery refuses honestly until a verified provider exists - references never fabricated. (Evidence: workflow.py adapters + tests)
- [x] Source credibility metadata (tier/verified/notes with coherence validation). (Evidence: validate_credibility tests)
- [x] Citation management: deterministic formatting, stable keys. (Evidence: tests)
- [x] Research reports: operator-authored sections + deterministic evidence inventory; markdown/json export. (Evidence: tests)
- [x] Evidence comparison with CONFLICT detection across sources (deterministic, positions reported). (Evidence: tests)
- [x] Source freshness labels (fresh/stale/archived) + conflicting-evidence handling. (Evidence: tests)

### Task 5 — Actual model execution integrity [COMPLETE]
- [x] Independent on-disk hashing of weight artifacts (streamed, deterministic combined sha256) and tokenizer artifacts; mismatch = refuse. (Evidence: gateway/weight_verification.py + tests)
- [x] Runtime binding BEYOND flags: require_independent_verification REFUSES traffic when on-disk verification is missing, STALE (age gate) or mismatched; the 006 flag upgrades labels only, never the gate. (Evidence: gateway/local.py + TestGatewayEnforcement)
- [x] Immutable manifest binding preserved and extended (reproducible canonical manifests unchanged). (Evidence: existing runtime_manifest tests still green)
- [x] Training authorization bound to the AUTHENTICATED OPERATOR (authorized_by must BE the authenticated operator) and EXACT scope (canonical adapter-training:<model>:<dataset> equality). (Evidence: training_manifest.py + tests)
- [x] Non-finite resource limits refused (NaN/inf bound nothing); inconsistent step caps refused (manifest vs resource envelope must agree). (Evidence: tests)
- [x] Checkpoint artifact verification: streamed file hashing, missing/mutated refused. (Evidence: checkpoints.py + tests)
- [x] Production promotion restrictions preserved. (Evidence: existing qualification tests still green)

### Task 6 — Lumi Studio, Voice and Vision [COMPLETE as provider-independent foundation]
- [x] Nine capability interfaces (text-to-image, image-editing, image-understanding, ocr, text-to-video, speech-recognition, text-to-speech, speech-translation, ghanaian-voice) with an EMPTY default registry; capability matrix reports unavailable; submission refuses 409; no fabricated outputs; no paid providers activated. (Evidence: media/providers.py + routes_media + tests)
- [x] Asset management (tenant-isolated content-addressed store), job tracking (queued/running/succeeded/failed/cancelled), cancellation (terminal-guarded), progress reporting, output provenance (provider/capability/job/timestamps), resource budgets (concurrency/daily/asset-bytes). (Evidence: media/jobs.py + migration 0011 + tests)
- [x] ghanaian-voice language scoping validated against the language registry (support, never accuracy claims). (Evidence: tests)

### Task 7 — Lumi Agents [COMPLETE as secure foundation]
- [x] Tool registry with permission classes; default registry ships ONLY deterministic side-effect-free tools. (Evidence: agents/tools.py + tests)
- [x] Task planning with pre-storage validation; execution checkpoints (per-step state persisted); task cancellation that is FINAL. (Evidence: agents/runtime.py + tests)
- [x] Human approval for consequential operations with SEPARATION OF DUTIES (submitter can never self-approve; tenant admins approve in-tenant, platform admins as global operators). (Evidence: approve route tests)
- [x] Auditing on every transition; resource budgets (steps + wall-clock); tool result validation (type + size caps) before persistence. (Evidence: tests)
- [x] No autonomous external side effects: external-write interface unimplemented and refused by default. (Evidence: tests)

### Task 8 — Integrated staging rehearsal [COMPLETE — hosted isolated rehearsal; production stays blocked]
- [x] Hosted rehearsal workflow (.github/workflows/staging-rehearsal.yml): Docker build (api + web), fresh-PostgreSQL clean migrations, migration rollback + re-upgrade, non-root container verification, document-storage permission probes, health/readiness, frontend/backend network bindings, backup + restore with DISPOSABLE data (pre-backup credentials must authenticate after restore), end-to-end authenticated journey. (Evidence: workflow file + hosted run)
- [x] Local database-level rehearsal against REAL embedded PostgreSQL: 10 integration tests passed including downgrade/upgrade reversibility of the full 0001-0012 chain. (Evidence: local run recorded in docs/STAGING_REHEARSAL.md)
- [x] No production deployment: production remains blocked pending the resource and deployment review named in the directive. (Evidence: docs/STAGING_REHEARSAL.md honest-gaps section)

### Cross-cutting fixes during DIRECTIVE 007
- [x] PR #7 CI lint failure fixed without touching ChatGPT's commit (12be630 on top of 284d8f4).
- [x] lxml dependency break resolved by pinning: python-docx's unpinned lxml bound resolved to a source-only release (6.2.1, no cp312 wheels) breaking CI installs; pinned 6.1.3 (wheel-available AND PYSEC-2026-87-clean; pip-audit reports zero known vulnerabilities). (Evidence: requirements.txt + docs/DEPENDENCIES.md)

---

## DIRECTIVE 008 progress (2026-11-30, branch feat/d008-genuine-ai-capabilities)

### Pre-work — integrate independently verified PRs [COMPLETE]
- [x] Merge PR #10 (review/d007-artifact-binding, head 9e13aa0) — ChatGPT's model artifact security corrections: weight verification evidence binds to the EXACT gateway artifact (unrelated successful digests rejected), symlinked artifact files refused, future-dated freshness evidence refused; 3 regression tests; hosted Foundation CI green (runs 46319141900/46319136662).
- [x] Merge PR #9 (research/hosted-smollm-baseline, head 4c06f45) — ChatGPT's first genuine pretrained model evaluation evidence preserved in-repo (LUMI-BASELINE-001: 2/24 strict exact matches, qualification FAILED; hosted CPU run 46319036595); research line preserved, no weights committed.

### Task 1 — Genuine AI inference integration [COMPLETE]
- [x] Isolated local model-serving runtime (src/lightworld_ai/serving/): OpenAI-compatible HTTP surface (/v1/models, /v1/chat/completions SSE + non-streaming, /v1/tokenizer, /v1/identity, /health, /ready, /v1/stats, per-generation cancel endpoint) designed to run in its own process (scripts/serve_local_model.py) - no DB, no tenant state, no app settings.
- [x] Actual model loading: engines must physically READ artifact bytes and return LoadedArtifactEvidence computed from the bytes read; the runtime cross-checks engine loaded-bytes hash against independent on-disk verification BEFORE serving; a mismatch refuses startup. Model-name checks are never treated as proof of loaded weights.
- [x] Two engine kinds, honestly separated: artifact-hash-deterministic (genuine artifact loading, deterministic artifact-grounded continuations - proves the serving pipeline, claims no intelligence) and transformers (genuine open-weight inference; refuses to construct without transformers/torch - no silent substitution).
- [x] Immutable artifact binding: on-disk hash must match the expected manifest value before load; load-time stat snapshot; stat-level tamper detection (structural drift) + full re-hash tier (same-size rewrites); sticky fail-closed poisoning (only a fresh reload clears it).
- [x] Resource controls: artifact size ceiling, bounded concurrent generations (capacity refusal, not unbounded queueing), per-request token budget ceiling, wall-clock generation budget; non-finite/non-positive limits refused at construction.
- [x] Cancellation: per-generation cancel events (endpoint + client disconnect), clean mid-stream abort, cancellation counters.
- [x] Context management: bounded conversation history within the engine context window (oldest-first truncation); single oversized message REFUSED instead of silently truncated.
- [x] Health monitoring: liveness/readiness split (ready = loaded + untampered + capacity), started/completed/cancelled/failed/active counters, last error, engine kind + token counter kind reported.
- [x] Gateway integration: LocalOpenWeightGateway.verify_loaded_weights() consumes GET /v1/identity (artifact sha256 computed from loaded bytes); new served-loaded-weights evidence tier recorded in verification reports; identity mismatch POISONS the gateway (refuses traffic); servers without /v1/identity honestly report unavailable. Genuine loopback uvicorn integration test included.
- [x] Research evidence integrated into the CENTRAL model registry: ingest gate verifies the full in-repo hash chain (canonical snapshot hash, benchmark hash, runner hash, per-domain score arithmetic, prediction counts, Apache-2.0 license, honesty flags); SmolLM2-135M-Instruct registered (open-weights-upstream) bound to the canonical combined artifact hash derived from pinned digests+sizes; EvalRun is external_execution (evidence record only, never promotable) recording the executed result EXACTLY (2/24, qualification FAILED); audit event persisted; re-binding other snapshots refused.
- Evidence: tests/test_serving_runtime_d008.py + tests/test_baseline_ingest_d008.py (48 new tests; full local suite 557 passed; ruff + mypy clean).

### Task 2 — Lumi intelligence routing [COMPLETE]
- [x] Capability-specific routing for all seven capabilities: general-conversation, mathematical-reasoning, code-generation, document-analysis, evidence-research, ghanaian-translation, structured-data-analysis. Deterministic rule-based classification (no model call, no randomness; conservative: ambiguous messages route to general conversation). (Evidence: routing/capabilities.py + tests)
- [x] Deterministic calculations routed to a VERIFIED calculation tool: the dual-method calculator (decimal recursive-descent + exact rational arithmetic) only reports agreement-verified results; percentage phrasing supported; non-arithmetic content, division/modulo by zero, oversized inputs refused fail-closed. (Evidence: routing/calculations.py + tests)
- [x] Chat integration: the router runs in front of the provider; pure-arithmetic messages stream the verified calculation answer (provider=verified-calculator-v1, tool provenance persisted, no citation-grounding claim); unavailable capabilities answer with honest refusals (code generation: no code-capable model provider wired; Ghanaian translation: no translation engine); the route SSE frame surfaces the decision early; the evidence citation guard still governs evidence-grounded answers while tool answers carry their own integrity contract (delta/terminal consistency + bounded output). (Evidence: routes_chat.py + tests/test_routing_d008.py)
- [x] Routing API: POST /routing/analyze (decision + capability matrix), POST /routing/calculate (verified dual-method execution), authenticated. (Evidence: routes_routing.py + tests)
- [x] Honest availability matrix: code-generation and ghanaian-translation report unavailable with explicit refusal reasons; nothing simulated as available. (Evidence: router.status() tests)
- Evidence: tests/test_routing_d008.py (57 new tests; full local backend suite 614 passed; ruff + mypy clean).

### Task 3 — Advanced knowledge retrieval [COMPLETE]
- [x] Hybrid semantic + keyword search with a deterministic RERANK stage fused into the base retriever (query phrase coverage, term coverage, numeric match, proximity density, length normalization); the permission contract is unchanged. (Evidence: knowledge/advanced.py rerank + retrieval.py integration + tests)
- [x] Evidence freshness: freshness tiers (fresh/recent/stale/undated; future timestamps are undated) with a bounded, documented decay applied to ranking - never zeroing; tiers reported per passage. (Evidence: advanced.py + tests)
- [x] Document-level provenance: every retrieved passage carries its full lineage (document identity, publisher, url, license, content version, chunk ordinal, retrieved-at, freshness tier). (Evidence: build_provenance + tests)
- [x] Cross-source conflict detection: passages from different sources discussing a shared context with divergent numbers are reported as conflicting evidence with both values, versions and freshness tiers; no verdict on who is right. (Evidence: detect_conflicts + tests)
- [x] Claim-level citation validation: per-claim statuses (supported-cited / supported-uncited / unsupported / citation-unbacked / informational) with supporting chunk ids and [n] markers. (Evidence: validate_claims + tests + POST /knowledge/validate-claims)
- [x] Production-shaped retrieval pipeline (retrieve_with_evidence): hybrid -> rerank -> provenance -> conflicts; exposed via POST /knowledge/retrieve (authenticated). (Evidence: tests over the seeded fixture corpus)
- [x] Approved-source acquisition workflow WITHOUT unauthorized ingestion: fail-closed gates (approved source, retrieval permission, EXACT host match against the registered source URL, scheme + length bounds, literal-IP SSRF guard with DNS enforcement deferred to the fetcher); audited proposals; the default fetcher REFUSES (no external fetching capability is active); execution requires a separately reviewed fetcher and still passes through the ingestion pipeline's own permission checks. (Evidence: knowledge/acquisition.py + POST /acquisition/propose (platform-admin) + tests)
- Evidence: tests/test_knowledge_advanced_d008.py (36 new tests; full local backend suite 650 passed; ruff + mypy clean).

### Task 4 — Training execution [COMPLETE]
- [x] The actual LoRA/QLoRA execution layer (research/training/execution.py): step scheduling, loss records, checkpoint cadence (content-addressed artifacts), evaluation hooks, adapter export with content hashes, reproducible job state persisted as JSON + verified checkpoints. (Evidence: executor tests)
- [x] Dataset validation on the runtime side: submission re-verifies the dataset binding (id + version + well-formed artifact hash), model artifact hash, manifest hash equality (the manifest cannot be widened in transit) and the explicit authorization block - before any execution. (Evidence: submission-gate tests)
- [x] Tokenization: the plan-level tokenizer configuration and deterministic script-coverage stats are bound to the manifest (existing infrastructure preserved); execution records token counts per step. (Evidence: step records + evaluation)
- [x] Training checkpoints: content-addressed (sha256 verified on recovery); integrity failures refuse recovery. (Evidence: checkpoint verification tests)
- [x] Interruption recovery: cancellation mid-run saves a checkpoint and marks the job interrupted; resume re-verifies the LAST checkpoint and continues; tampered checkpoints refuse recovery; job state survives executor restarts. (Evidence: recovery tests)
- [x] Evaluation + adapter export: post-run evaluation metrics recorded; adapter export with per-file + combined hashes. (Evidence: completion tests)
- [x] The GENUINE torch-peft backend (lazy torch+peft+transformers import; loads the bound artifact, applies LoRA config, runs the optimizer loop) fails closed without the libraries - no substitution; the labelled deterministic-reference backend exercises the pipeline only and flags genuine_training=False everywhere (never evidence of training). (Evidence: backend gate tests)
- [x] The standalone training-runtime SERVICE (research/training/service.py + scripts/serve_training_runtime.py): the /jobs contract the main API's training-execute route submits to (submit, status, cancel, resume; optional shared secret; own process isolation). (Evidence: service tests)
- [x] Training execution remains DISABLED until model, dataset, resource and authorization gates pass (the upstream fail-closed validation is unchanged and the runtime re-verifies every gate on its side).
- [x] ChatGPT's independent model comparison experiments NOT duplicated: LUMI-BASELINE-001 evidence is integrated as evidence records only; no new model comparison experiments were run.
- Evidence: tests/test_training_execution_d008.py (21 new tests; full local backend suite 671 passed; ruff + mypy clean).

### Task 5 — Multimodal intelligence [COMPLETE]
- [x] Research of commercially usable open-weight models for all six domains (OCR, image understanding, image generation, speech recognition, speech synthesis, translation) with license verification from public sources (research date 2026-11-30); non-commercial candidates EXPLICITLY EXCLUDED and recorded (NLLB-200 CC-BY-NC, FLUX.1-dev non-commercial, Tower CC-BY-NC). Ghanaian-language speech gap documented honestly (no verified commercial ASR/TTS for Twi/Ewe/Ga/Dagbani yet). (Evidence: docs/MULTIMODAL_MODEL_RESEARCH.md with per-section sources; retrieved via web search)
- [x] Runtime adapters implemented (media/adapters.py): local, operator-provisioned adapters for the researched candidates - TransformersVisionAdapter (SmolVLM/Qwen2.5-VL class vision+OCR), TesseractOcrAdapter (with an engine-BINARY gate), DiffusersImageAdapter (FLUX.1-schnell), WhisperAsrAdapter, KokoroTtsAdapter, MadladTranslationAdapter. Every adapter refuses to construct without its engine libraries (fail-closed, no substitution) and binds LOCAL weights (combined sha256 into job provenance; nothing auto-downloads). (Evidence: adapter tests)
- [x] GENUINE local OCR executed in tests: the installed Apache-2.0 tesseract engine reads real rendered text end-to-end (the one media capability genuinely runnable on this deployment). (Evidence: TestGenuineOcrRun)
- [x] The researched model catalog exposed at GET /media/models/catalog (research-only payload: commercial-use flags, licenses, size classes, exclusions; clearly labelled research). (Evidence: endpoint tests)
- [x] Honesty contract preserved: the media provider REGISTRY stays EMPTY by default, capability matrix reports unavailable, job submission still refuses; no large models downloaded onto the shared VPS; no paid provider activated. (Evidence: registry/endpoint tests)
- Evidence: tests/test_media_adapters_d008.py (16 new tests; full local backend suite 687 passed; ruff + mypy clean).
