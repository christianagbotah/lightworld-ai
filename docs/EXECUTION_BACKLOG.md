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
- [x] The researched model catalog exposed at GET /media/models/catalog (research-only payload: commercial-use flags, licenses, size classes, exclusions; clearly labelled research). (Evidence: endpoint tests)
- [x] Honesty contract preserved: the media provider REGISTRY stays EMPTY by default, capability matrix reports unavailable, job submission still refuses; no large models downloaded onto the shared VPS; no paid provider activated. (Evidence: registry/endpoint tests)
- Evidence: tests/test_media_adapters_d008.py (18 tests after addendum A added the GENUINE OCR execution tests - TestGenuineOcrExecution renders real text into a real image and reads it back through the installed tesseract engine; see the addendum A section below).

## DIRECTIVE 008 MANDATORY ENGINEERING ADDENDUM (2026-11-30, branch feat/d008-genuine-ai-capabilities)

ChatGPT independently reviewed remote commit 1631261 (hosted CI run
46325854432: 686 passed, 1 failed - missing pytesseract) and identified
critical gaps. All five addendum sections were implemented and verified:

### Addendum D — preserve independent research [COMPLETE]
- [x] PR #11 (research/qwen3-small-baseline, 849bab4) merged: the hosted
  LUMI-BASELINE-002 evidence preserved in-repo (Qwen3-0.6B, pinned
  Apache-2.0 snapshot revision c1899de2, hosted CPU run 46329044465).
- [x] The exact EXECUTED runner is now preserved per-baseline inside each
  evidence dir (runner.py, verified by hash) - the live
  research/lumi_lab/v1/baseline.py evolves, so each chain binds the exact
  executed code instead of a mutable file.
- [x] LUMI-BASELINE-002 integrated into the central model registry through
  the generalized fail-closed ingest gate (BaselineSpec): Qwen3-0.6B
  registered artifact-bound; EvalRun external_execution (never promotable);
  audit event persisted. BOTH negative qualification results recorded
  EXACTLY: SmolLM2 2/24 (8.33%) FAILED; Qwen3-0.6B 5/24 (20.83%) FAILED;
  NEITHER model is approved for production. (Evidence:
  tests/test_baseline_ingest_d008.py - 20 tests incl. per-baseline chain
  verification, preserved-runner refusal, tamper refusal, cross-baseline
  shared-suite binding, promotion refusal, audit events.)

### Addendum A — correct hosted CI / genuine OCR (issue #12) [COMPLETE]
- [x] requirements.txt pins the audited OCR dependency set
  (pytesseract==0.3.13 + Pillow==13.0.0; 11.3.0 carried five known
  advisories; pip-audit clean on the full pin set).
- [x] Hosted CI provisions the ACTUAL tesseract binary + English
  traineddata explicitly (apt-get tesseract-ocr tesseract-ocr-eng) and
  verifies them BEFORE the suite (version, language list, eng assertion).
- [x] REAL OCR execution test, separate from dependency-absence gates:
  genuine text rendered into a genuine image and read back through the
  installed engine end-to-end; executed for real locally (tesseract 5.5.0,
  2 passed 0 skipped) and in hosted CI behind the explicit provisioning
  gate. (Evidence: tests/test_media_adapters_d008.py
  TestGenuineOcrExecution + .github/workflows/ci.yml OCR step.)

### Addendum C — correct genuine inference [COMPLETE]
- [x] CONSISTENT artifact hashing: every engine computes its loaded-bytes
  evidence over exactly the weight-suffix set the gateway verifies, so a
  STANDARD snapshot (safetensors + tokenizer/config JSON) passes the
  runtime identity comparison (the previous weights+JSON hashing made
  standard snapshots fail it).
- [x] SEPARATE tokenizer verification: the tokenizer artifact hash is
  computed independently (never mixed into the weight hash) and a
  configured tokenizer expectation that the engine cannot evidence refuses
  startup.
- [x] OFFLINE-ONLY loading (local_files_only=True, asserted on the real
  from_pretrained calls) and remote code DISABLED (trust_remote_code=False,
  asserted the same way).
- [x] SAFETENSORS enforcement: pickle-format weights (.bin/.pt/.pth/.ckpt)
  refused; gguf refused for the transformers path; artifact without
  .safetensors refused.
- [x] GENUINE token streaming: generation through TextIteratorStreamer in
  a dedicated worker thread; chunks yielded as the model decodes them
  (never post-chunked). Streamed concatenation equals non-streaming
  generation (asserted on real inference).
- [x] EFFECTIVE generation cancellation: a should_stop hook (cancel event
  OR wall-clock deadline) consulted by a StoppingCriteria INSIDE the
  generate loop - the COMPUTE stops, not merely the consumer; engine
  stream closed explicitly on completion/abort/disconnect; outcome
  counters exact.
- [x] Executed FOR REAL on torch 2.6.0+cpu + transformers 4.49.0 against a
  tiny locally-built safetensors artifact. (Evidence:
  tests/test_genuine_inference_d008.py - 14 tests, 0 skipped locally.)

### Addendum B — correct genuine model training (PR #13) [COMPLETE]
- [x] PR #13 (review/d008-training-gate, 7566bd5) merged; its fail-closed
  correction is preserved in substance: execution still fails closed until
  the VERIFIED dataset artifact is consumed (permanent contract).
- [x] LOAD AND VERIFY the actual dataset artifacts: the registered dataset
  (items + splits) travels with the manifest; per-item sha256 recomputed;
  canonical artifact hash must equal the binding - tampered/missing
  datasets refuse execution.
- [x] TOKENIZE the verified training examples with the base-model artifact
  tokenizer (offline, remote code disabled); genuine batches with
  padding-masked labels.
- [x] SEPARATE train/validation/independent-test splits: all three must
  exist and partition the items exactly once; evaluation reports validation
  loss AND independent test loss.
- [x] GENUINE supervised fine-tuning: real forward/backward/optimizer/
  scheduler steps over deterministic seeded epoch order (trainable adapter
  parameters only).
- [x] LoRA vs QLoRA actually distinct: LoRA = adapters over the
  full-precision base; QLoRA = 4-bit bitsandbytes on CUDA, REFUSES
  everywhere else (no simulated quantization).
- [x] Checkpoints save adapter tensors + optimizer state + scheduler
  state + RNG states + data-order cursor; recovery RESTORES all of them
  after content-addressed verification (resume defers restore until
  begin() constructs the backend).
- [x] UNINTERRUPTED-VS-RESUMED CONSISTENCY VERIFIED FOR REAL: the resumed
  run's post-restore losses match the uninterrupted trajectory exactly and
  the final adapter combined hash is IDENTICAL.
- [x] Resource limits enforced (step budget, wall-clock budget, genuine RSS
  memory ceiling) + authorization gates re-verified on the runtime side.
- [x] Executed FOR REAL on torch 2.6.0+cpu + transformers 4.49.0 + peft
  0.14.0; independently verified in hosted CI via the new genuine-ai job.
  (Evidence: tests/test_genuine_training_d008.py - 11 tests, 0 skipped
  locally, incl. adapter-tensors-differ-from-initialization and batches
  consumed strictly from the verified train split.)

### Task 6 — professional application experience [COMPLETE]
- [x] Markdown/tables/math/code rendering: hand-rolled dependency-free
  XSS-safe renderer (React elements only, no dangerouslySetInnerHTML)
  covering headings, bold/italic/strikethrough, inline code, fenced code
  blocks with copy button, GFM tables, nested lists, blockquotes,
  http(s)-only links and $...$/$$...$$ math notation; assistant,
  streaming and user bubbles all render through it.
- [x] Conversation search: sidebar search box filters conversations by
  title with live match count and explicit empty state.
- [x] In-chat file attachments: composer uploads through the REAL document
  pipeline (scan, quarantine, provenance), per-chip states (uploading /
  in-library / quarantined / failed), and the file KINDS ride with the
  turn (ChatRequest.attachment_kinds) so the capability router upgrades
  document/spreadsheet routing honestly.
- [x] Model + capability selection: header selector (GET
  /routing/capabilities) shows the seven capabilities with availability
  and refusal reasons, registered models with FAILED qualification
  statuses, and the deterministic-serving note; the live routing decision
  for the last turn shows as the header chip (route SSE frame consumed).
- [x] Streaming indicators, research citation panel, settings + language
  preference, accessible light/dark themes, professional loading/empty/
  error states: preserved from the existing implementation and re-verified
  through the rendered browser regressions.
- [x] RENDERED browser regression tests for the new workflows: markdown
  table/code/bold in a sent message, search filtering, CSV attachment
  through the real pipeline + chip on the sent message, honest capability
  panel + arithmetic routing chip (Mathematical reasoning ->
  verified-calculator-v1, answer 14). (Evidence:
  tests/browser/test_rendered_ui_e2e.py TestDirective008ProfessionalUi -
  12 browser tests green against the rendered production Next.js UI.)

### Task 7 — production security [COMPLETE; production promotion stays DISABLED]
- [x] DISTRIBUTED rate limiting: the window lives in the database
  (rate_limit_hits, alembic 0013) so every process/replica enforces ONE
  shared sliding window (per-bucket advisory lock on PostgreSQL); an
  unreachable shared store REFUSES (fail-closed). Proven across two
  COMPLETE app instances over one shared database enforcing a single chat
  window. (Evidence: tests/test_rate_limits_d008.py - 7 tests.)
- [x] Parser PROCESS isolation: document parsing runs in a dedicated
  worker process (spawn); worker pid recorded in parse notes (genuine
  isolation evidence), crash -> honest quarantined outcome, hang bounded
  by timeout with pool rebuild. (Evidence:
  tests/test_documents_isolation_d008.py - 5 tests.)
- [x] Storage reconciliation (D007 T2), authenticated runtime verification
  (serving identity proof + shared-secret training runtime), payment
  reconciliation (billing sweeps), account security (argon2 + throttles +
  revocation), release artifact integrity (sha256 manifests): in place from
  earlier directives and re-verified by the full suite.
- Evidence: full local backend suite 739 passed; browser 12 passed;
  integration 10 passed (pgserver); research suite OK; ruff + mypy clean;
  frontend tsc + eslint clean.

### Finalization (directive E) [in progress]
- [x] All addendum corrections A-D implemented with genuine execution
  evidence; Task 6 browser-verified; Task 7 completed.
- [ ] Complete hosted Foundation CI (all jobs) on the branch.
- [ ] Docker staging rehearsal on the branch.
- [ ] Consolidate into main; refresh DR artifacts + worklog.

## DIRECTIVE 009 — Ghanaian intelligence, genuine model adaptation, integrated AI services

### Session verified state
- Directive 008 independently verified on canonical main @ 3cd0865
  (hosted Foundation CI + Docker staging rehearsal both green).
- LUMI-BASELINE-003 (PR #14) MERGED to main (2e79b45): Qwen3-1.7B,
  14/24 strict exact matches (58.33%), genuine CPU inference, verified
  pinned Apache-2.0 snapshot, hosted run 46344189288; historical hashes
  and preserved evaluation scripts untouched.
- PR #15 (training runtime security corrections) MERGED to main
  (99ef266) after green CI: all job operations authenticated, serialized
  single-job admission, strong-secret requirements (E501 lint fix
  a1e5582 was the only CI blocker).
- LUMI-BASELINE-003 bound through the fail-closed ingest gate (external
  execution record; never promotable; three-baseline chain verified).

### Task 1 — Complete training integrity [COMPLETE]
- [x] Immutable split bindings (submission + begin gates; tampered split
  assignments refuse). tests/test_dataset_integrity_d009.py
- [x] Duplicate/near-duplicate detection across train/eval boundaries
  (word-set + shingle Jaccard >= 0.8; exact duplicates; fail-closed).
- [x] Safe checkpoint serialization (safetensors + canonical JSON; no
  torch.load(weights_only=False) anywhere; lossless int-keys/tuples/
  RNG; uninterrupted-vs-resumed re-proven).
  tests/test_safe_checkpoint_d009.py
- [x] Checkpoints bound to exact job + manifest (write/restore/recovery
  gates). 
- [x] Reliable failed-state persistence (atomic writes; begin/step/
  budget failures recorded). tests/test_training_integrity_d009.py
- [x] Actual CPU/wall-clock/memory limits per step (+ GPU ceiling in the
  genuine backend).
- [x] Complete ML stack pinned + audited (requirements-ml.txt;
  torch 2.15.0+cpu / transformers 5.24.1 / peft 0.22.0; ZERO pip-audit
  advisories; CI audits with zero tolerance).
  tests/test_ml_stack_d009.py
- [x] Isolated single-job workers + controlled multi-worker scheduling
  (one job per process, private workdir, bounded admission, durable
  cross-process cancellation). tests/test_training_workers_d009.py
- [x] Cancellation + recovery across process restarts (durable marker,
  stale-running recovery, resume-from-verified-checkpoint).

### Task 2 — Ghana National Knowledge Engine [CORE COMPLETE]
- [x] Sector registry (education, agriculture, economics, business, law,
  healthcare, engineering, taxation, public services).
- [x] Source licensing + COMMERCIAL-USE review (fail-closed; training
  requires the commercial-use determination; public accessibility is
  never a license).
- [x] Incremental indexing (unchanged chunks keep rows + embeddings).
- [x] Human content review + fail-closed serving gate (synthetic
  fixtures exempt; real content needs an APPROVED review).
- [x] Dataset export for authorized training (all gates; splits bound
  through the Task 1 integrity module; audited).
- [x] Admin API: /sources/{id}/review, /sources/{id}/content-review(+/
  content-reviews), /knowledge/export-training-dataset.
  tests/test_knowledge_engine_d009.py + test_knowledge_admin_d009.py
- [ ] Approved acquisition-worker execution loop (fetcher seam stays
  refusing on this deployment — no external fetch approved).

### Remaining directive work
- [ ] Task 3 — LumiBench-GH expansion (public/private held-out split,
  expert-reviewed questions, Ghanaian languages, math/logic, coding,
  source-based accuracy, translation, safety/privacy, hallucination,
  abstention; synthetic benchmarks never qualify commercial release).
- [ ] Task 4 — genuine model-powered application (inference gateway for
  the best independently qualified model; Lumi Chat/Code/Research/
  Documents with verified tenant-document attachments; model-aware
  routing, tool execution, grounding, budgeting, validation).
- [ ] Task 5 — multimodal services review (verified local runtimes
  only; unavailable capabilities stay disabled; nothing fabricated).
- [ ] Task 6 — commercial readiness (Hubtel contract research, settlement
  reconciliation, entitlements, usage accounting, admin, security; no
  live payments without authorization).
- [ ] Task 7 — release preparation (staging packages, monitoring,
  backup/restore, rollback, UAT) + branch consolidation into main after
  full green CI.

## DIRECTIVE 009 CONTINUATION session (2026-11-30) — main @ 8eec215

PR #17 (review/d009-index-preservation: preserve document content during
incremental knowledge refresh) reviewed in full and MERGED after green CI
as 1811218 — one-to-one chunk-occurrence matching, incoming-order ordinal
reassignment, FOR UPDATE serialization of version allocation and
full-snapshot acceptance on partial change.

Engineering corrections delivered on top of PR #17 (3387db8; 9 regressions):
- [x] Near-duplicate document revisions are INGESTED, never discarded: the
  acceptance gate is a genuine ordered-chunk-sequence change (a revised
  tax rate in highly similar text is a replacement snapshot);
  duplicate detection is provenance reporting only; legacy all-duplicate
  quarantine retained for byte-identical chunk sequences.
- [x] Content approvals bind to immutable content hashes + source versions:
  knowledge_content_reviews.content_sha256 (migration 0015); serving
  requires version AND hash match; stale/unbound reviews never serve;
  reviews of non-current versions refused; admin surfaces the bound hash.
- [x] Worker-level resource limits cannot be bypassed by hung steps:
  max_step_seconds watchdog (persisted failed state + force_exit so the
  worker dies despite the stuck thread); scheduler-enforced wall-clock
  budgets with SIGKILL + durable budget_exceeded.json marker; worker logs
  drain to per-worker files (never OS pipes); worker directories unique
  per spawn (isolation across scheduler restarts).

### Task 2 — Ghana National Knowledge Engine [COMPLETE] (0c2c75c)
- [x] Approved-source acquisition worker: bounded queue + deterministic
  beats (run_once); gates re-run at execution time; bounded transient-only
  retries with exponential backoff (permission failures terminal).
  tests/test_acquisition_worker_d009.py
- [x] Safe network access: SafeNetworkFetcher — connect-time SSRF
  re-validation (every resolved address re-checked against banned
  networks before dialling), timeouts, size ceiling, no redirects,
  text-only content types. Default fetcher remains REFUSING.
- [x] Freshness monitoring: due_refreshes/enqueue_due_refreshes (stale,
  never-refreshed, optional aging) + admin API
  (POST /admin/acquisition/refresh, GET /admin/acquisition/due).
- [x] Document parsing + provenance through the canonical pipeline;
  ingestion verification re-reads persisted state (hash binding, chunk
  count, provenance event, freshness stamp) — never auto-approves
  content: real sources report awaiting human review.
- [x] Sector registry expanded to EVERY previously requested Ghanaian
  industry/public service: finance, logistics, construction, mining,
  culture, religion, tourism, employment, real-estate, telecoms.

### Task 3 — LumiBench-GH [COMPLETE] (52e0d1a + e188b46)
- [x] Benchmark suite versioning: immutable, content-hashed compositions
  (benchmark_suites, migration 0016) with public-dev vs private-held-out
  visibility; append-only versions; held-out registration requires
  justification. tests/test_benchmark_management_d009.py
- [x] Expert-review independence: items carry author; an author can never
  review their own item.
- [x] Contamination detection: exact dataset matches (suite item hashes
  vs dataset manifests), cross-visibility leaks (symmetric), near
  duplicate shingle overlap between suites.
- [x] Private held-out evaluation: verdict skeletons only
  ({item_id, domain, correct}) — question/answer/citations/violations
  never persisted for held-out items.
- [x] Genuine qualification gates: held-out + exact model binding +
  verified scope + contamination-free + pass-rate threshold; synthetic-only
  evidence NEVER qualifies (today it refuses everything — zero verified
  items exist; the honest state). Admin API: suites, contamination-scan,
  qualification.

### Task 4 — Model-powered application [COMPLETE] (12ce997)
- [x] Tenant-authorized document attachments: attachment_document_ids
  resolve against the tenant's OWN library (cross-tenant 404, non-ready
  409, textless 409); verified content becomes provider evidence;
  citation guard validates against exactly that evidence.
  tests/test_model_applications_d009.py
- [x] Capability routing derives attachment kinds from the REAL documents
  (client labels only add kinds); route frame records verified ids/kinds.
- [x] Genuine document question answering: /documents/{id}/question
  answers through the wired inference runtime with citation-guard verdict,
  provider identity, citations and stream consistency reported honestly;
  keyword lookup remains labelled supporting evidence.

### Task 5 — Multimodal intelligence [COMPLETE] (ad2053b)
- [x] DiffusersVideoAdapter (text-to-video): local-weights video pipeline
  adapter; bounded frames/dimensions; output rendered from the pipeline's
  actual frames — never fabricated.
- [x] GhanaianSpeechAdapter (ghanaian-voice): language-scoped fail-closed
  speech (registry language + engine DECLARED coverage; Whisper/Kokoro
  declare no Twi/Ewe/Ga/Dagbani/Fante coverage so construction refuses
  honestly); declared coverage unlocks the seam without contract changes.
- [x] Catalog: license-verified text-to-video candidates (Wan2.1-T2V-1.3B
  Apache-2.0, LTX-Video small, Mochi-1 preview; HunyuanVideo EXCLUDED) +
  the honest ghanaian-voice entry (EXCLUDED today).

### Task 6 — Commercial readiness [COMPLETE] (b42c678)
- [x] Hubtel contract verification: billing/compliance.py readiness review
  workflow (HubtelReadinessModel, migration 0017) — approved requires
  EVERY checklist item verified; gaps convert approval to refusal naming
  them; latest decision gates production paid checkouts; later refusal
  re-closes. tests/test_billing_compliance_d009.py
- [x] subscribe() production gate: paid checkouts require the approved
  review AND a real provider (never the offline sandbox ledger).
- [x] HubtelProductionProvider: doubly gated (credentials + webhook
  secret + explicit enable; HMAC-verified webhooks only) + admin API
  POST/GET /admin/billing/hubtel/readiness.
- [x] Payment reconciliation, usage accounting, subscription management,
  security and administration (existing D006 stack) re-verified with the
  new gates: 904 tests total at that commit.

### Task 7 — Release preparation [COMPLETE] (d50d712 + 8eec215)
- [x] Resource sizing: scripts/resource_sizing.py — executable, versioned
  (sizing-2026-11-30), configuration-driven; disabled capabilities cost
  ZERO and are listed; +30% margin explicit. docs/RESOURCE_SIZING.md.
- [x] Comprehensive UAT: scripts/uat.sh driver (health/ready, register,
  login, grounded chat turn with SSE frames, document upload + QA, billing
  catalogue) with timestamped evidence to deploy/uat/<stamp>/; hosted
  browser E2E recorded as referenced evidence; docs/UAT.md runbook with
  the manual acceptance checklist.
- [x] Staging packages, monitoring, backups, rollback: existing D006 ops
  layer re-verified (deploy_staging.sh, monitor.sh, backup/restore/
  rollback.sh, PRODUCTION_READINESS.md release gates).
  tests/test_release_preparation_d009.py

### Independent model research (observed, NOT modified)
- PR #16 (research/qwen3-4b-bf16, ChatGPT): Qwen3-4B BF16 CPU evaluation
  COMPLETED with all checks green — frozen 24-case suite: 21/24 correct
  (87.5%), real CPU inference, pinned public weights verified. The PR
  remains OPEN for ChatGPT's evidence integration; nothing was
  duplicated or modified.

---

## DIRECTIVE 010 — Genuine Intelligence, Ghanaian Knowledge and Controlled Beta Readiness (2026-11-30)

Session state: main @ 58ed092 = d17f69e + PR #16 merge (LUMI-BASELINE-004
evidence integrated after hosted CI success on 84b82af). PR #18
(LUMI-ADAPT-001, ChatGPT) remains OPEN and untouched.

### Task 1 — Genuine integrated AI runtime [COMPLETE] (branch feat/d010-task1-runtime)

- [x] Real-model staged journey: scripts/staging_journey.py boots the
  ISOLATED serving runtime (its own process) with a hash-verified
  pretrained artifact AND the real FastAPI backend (second process,
  chat_provider=local-open-weight), then drives genuine loopback HTTP
  through: artifact pre-flight, serving identity proof, real process RSS,
  register/login, session create, tenant document upload (signature
  scanner verdict + isolated parse), grounded SSE streaming turn
  (route/delta/citation/done with the fail-closed citation guard live),
  document QA, mathematical tool routing (144*12=1728 verified=True),
  conversation history, mid-stream cancellation, concurrent generations
  (3 parallel) and final serving stats. 14/14 steps OK with
  HuggingFaceTB/SmolLM2-135M-Instruct @ 12fd25f7 (Apache-2.0; README
  license section recorded as in-repo evidence):
  deploy/staging_journey/20261130T092507Z/journey.{json,md}
- [x] Artifact provisioning with fail-closed licensing:
  scripts/provision_model_artifact.py resolves the hub license tag,
  refuses non-allow-listed families BEFORE download (Apache-2.0/MIT
  only), requires in-repo license evidence (LICENSE file or README
  section), and writes manifest.json (weights-only sha256, tokenizer
  sha256, file inventory). manifest.json is EXCLUDED from the identity
  hashes everywhere (provenance ABOUT the artifact, not part of it).
- [x] Quantization research IMPLEMENTED + MEASURED:
  src/lightworld_ai/serving/quantization.py (torch dynamic int8; packed
  qint8 tensors counted for real; honest notes when an artifact gains no
  storage reduction). docs/QUANTIZATION_RESEARCH.md records the trade-off
  table (torchao/ONNX/GGUF recorded-not-activated; bitsandbytes excluded
  as CUDA-only; no paid infrastructure). A quantized candidate would
  still need its own manifest + evaluation gates before serving.
- [x] Process memory evidence: serving /health now reports genuine
  process_rss_kib + peak_rss_kib (measured, never estimated).
- [x] HANG-PREVENTION FIX (genuine defect found by the journey): a prompt
  longer than the model's positional capacity crashed the generation
  worker BEFORE the first token and the unbounded TextIteratorStreamer
  wait wedged the stream forever. Fixed: (a) the engine refuses such
  prompts HONESTLY and fast using the REAL tokenizer against the model's
  recorded positional capacity; (b) streamer waits are BOUNDED
  (stream_timeout_seconds) and worker crashes are always surfaced
  (future.result drained); (c) the runtime records the failure in its
  health counters and surfaces it as an SSE error event. Regressions:
  tests/test_staging_journey_d010.py.
- [x] Hosted-CI journey equivalent: the D010 test module runs the SAME
  journey with a locally built tiny genuine artifact (n_positions=1024)
  over two real loopback uvicorn servers — no hub download needed in CI.
- [x] Local verification at commit time: 942 local tests green; ruff +
  mypy (128 files) clean.

### Task 2 — Ghanaian knowledge acquisition [REGISTER COMPLETE; ingestion blocked by design] (this increment)

- [x] SPECIFIC documents/datasets identified across ALL required sectors
  (education, agriculture, taxation, economics, business, public
  services, engineering, Ghanaian languages) with primary rights
  evidence + retrieval dates: src/lightworld_ai/knowledge/
  acquisition_candidates.py + docs/GHANA_ACQUISITION_CANDIDATES.md.
- [x] Rights findings recorded honestly: GhaLII and GhanaNLP are
  CC BY-NC 4.0 (non-commercial ONLY; commercial training REFUSED without
  written permission); GRA/NaCCA/MoFA/GSS material is openly published
  but carries NO express license (blocked-pending-rights); data.gov.gh's
  license page was UNREACHABLE on retrieval (blocked); GS 1201 building
  code is a sold standard (requires-approval).
- [x] Fail-closed contract enforced IN CODE (tests):
  zero authorized candidates, zero commercial-training intents, no
  automatic approval path, human review mandatory, evidence+date
  required per candidate, freshness facts recorded (Act 1151 effective
  2026-01-01 revises Act 870; CPI monthly; editioned volumes).
- [ ] Obtain written publisher approvals (external, per candidate);
  ingestion remains zero until a candidate flips to authorized WITH
  evidence + human review.

### Task 3 — Independent evaluation [COMPLETE] (this increment)

- [x] LumiBench-GH expanded with ORIGINAL development questions across
  the SEVEN capability axes (factual accuracy, numerical reasoning,
  coding, language comprehension, translation, citation fidelity,
  safety): lb-cap-*-001 items + self_contained_value scoring; the
  deterministic provider's honest failures recorded (gh-languages 0.5,
  full-bank passed=False). tests/test_lumibench.py updated to the real
  numbers.
- [x] Genuinely independent held-out evaluation:
  research/lumibench/heldout.py — confidential content OUTSIDE the repo,
  dual-digest integrity (self digest + sealed file sha256), fail-closed
  loading, per-axis scoring, production qualification gate (sealed digest
  match + ALL seven axes >= 0.70). lumibench-heldout-v1 (14 items, all
  axes) authored + provisioned 2026-11-30; ONLY the sealed digest is in
  the repo (pinned by a no-content-leak test).
- [x] No synthetic-only qualification: the held-out gate refuses runs
  whose digest does not match the seal or that miss any axis;
  synthetic development results alone can never qualify a model.
- [x] Confidential held-out data never published (tests enforce).

### Task 4 — Ghanaian language intelligence [EVALUATION HARNESS COMPLETE; native review pending] (this increment)

- [x] Research register of commercially permitted resources for the five
  priority languages (src/lightworld_ai/languages/resources.py):
  Common Voice Twi = CC0 (commercially permitted, 996 clips recorded);
  FLORES+ = CC BY-SA 4.0 share-alike, EVALUATION-ONLY per its card;
  GhanaNLP corpora = CC BY-NC 4.0 (non-commercial only); KASA-42 and
  mGhana-ST = license UNVERIFIED (nothing may be used). Coverage report
  is honest: only Twi has a permitted resource today.
- [x] Measurable evaluations implemented
  (src/lightworld_ai/languages/capability_eval.py):
  tokenizer fertility + unknown-word rate against a genuine local
  tokenizer; chrF + exact-match translation scoring; genuine WER/CER
  (verified on classic examples); multiple-choice comprehension scoring;
  TTS round-trip contract (requires BOTH real providers; honest
  unavailable otherwise).
- [x] NO fabrication: Ga/Fante/Dagbani translation references are
  REFUSED until native-speaker-authored references exist; every result
  records reference_origin and native_review_claimed=False; speech
  status reports unavailability with reasons.
- [ ] Native-speaker reference authoring (gaa/fat/dag) - external;
  Common Voice Twi ingestion remains gated by the acquisition workflow.

### Task 5 — Genuine multimodal capabilities [OCR + TTS EXECUTED; rest honestly unavailable] (this increment)

- [x] OCR round-trip against INDEPENDENT fixtures
  (media/multimodal_verification.py): known texts rendered at
  print-quality resolution and read through tesseract 5.5.0; similarity
  >= 0.9 per case; engine version recorded; a garbled fixture FAILS
  honestly (failures are failures).
- [x] TTS EXECUTED through espeak-ng: real WAV synthesis verified
  structurally (RIFF header, frame rate, duration) and energetically
  (non-silence RMS) - independent expectations, not self-claims. CI
  provisioning extended (espeak-ng) so the genuine TTS test runs hosted.
- [x] Capability report keeps speech-recognition, vision-inference,
  image-generation and video-generation UNAVAILABLE with explicit
  reasons (no wired ASR provider; no verified vision weights; no
  functional image/video model on available compute). The WER/CER
  harness + Common Voice Twi (CC0) are recorded as the ready path for
  ASR once a provider is verified.
- [x] tests/test_multimodal_d010.py: OCR fixtures, TTS structural
  verification, engine-absence refusals, report honesty.

### Task 6 — Controlled beta preparation [USER FEEDBACK + INCIDENT REPORTING DELIVERED] (this increment)

- [x] User feedback + incident reporting (THE beta-readiness gap):
  POST /api/v1/feedback (feedback | incident; categories
  bug/feature/general/billing/language/performance; incident severities
  low/normal/high/critical; feature requests can NEVER be incidents);
  users see only their own submissions; platform-admin triage view
  (/feedback/tenant) sees all tenants; status transitions
  (open/acknowledged/resolved/declined) with audited admin responses;
  every submission and mutation is audited; anonymous submission refused
  (401). Model UserFeedbackModel + migration 0018_d010_feedback
  (PostgreSQL integration suite re-verified).
- [x] Already-verified beta surfaces re-checked: secure registration/
  login (JWT+argon2, enumeration-proof recovery), model-powered
  workspace, subscription/usage management (settlement-gated),
  administrator controls (strict platform/tenant separation), monitoring
  + resource limits (distributed rate limits, quotas, serving budgets),
  backup/restore scripts, deploy/rollback runbooks, browser UAT suite.


### Task 7 — Commercial infrastructure [COMPLETE] (this increment)

- [x] Invoice engine (src/lightworld_ai/billing/invoices.py + models
  InvoiceModel/InvoiceLineModel + migration 0019_d010_commercial):
  draft -> issued -> paid and draft|issued -> void, every mutation
  audited; INV-YYYYMM-NNNNN numbering (unique-constrained, sequential
  per billing month); Decimal money math (2dp, half-up).
- [x] ONE path to paid: the generic transition machinery refuses paid
  outright; only mark_paid() can set it and it requires a linked
  payment transaction that is same-tenant, confirmed AND
  settlement_verified (the DIRECTIVE 006 entitlement gate), and not
  already bound to another non-void invoice (no double-charging).
- [x] No double billing of usage: metered lines record source
  usage-event ids; generation excludes events attached to any non-void
  invoice; voiding RELEASES events (corrected re-issue possible);
  issued/paid keep them locked. Metered unit prices come from the
  reviewed catalog (chat_message = 0.0 GHS: chat is included in plan
  quotas; the line documents volume without double-billing).
- [x] No invented tax: tax_rate_bps (0..3000, schema-bounded) is
  explicit input with a recorded tax_label naming its origin; a
  non-zero rate without a label is refused; labelled rates compute
  exactly (199.00 @ 150bps -> 2.99 / 201.99 verified in tests).
- [x] Controlled-beta program (billing/beta_program.py +
  BetaInviteModel/BetaParticipationModel): platform-admin minted
  cohort-scoped invite codes (BETA- + 128-bit secret) with redemption
  caps, expiry and revocation enforced at redeem time; redemption
  requires EXACT acceptance of the pinned terms version
  (BETA_TERMS_VERSION = beta-terms-2026-11-30-v1, docs/BETA_TERMS.md -
  mismatch refused, no silent consent upgrade); one participation per
  user (unique); leaving recorded, never erased; audits reference the
  invite ID, NEVER the code value.
- [x] Routes (api/routes_commercial.py, prefix /api/v1/commercial):
  tenant-scoped invoice reads (cross-tenant -> 404), platform-admin-only
  generate/issue/paid/void; beta admin surface (invites/revoke/
  participants) and user surface (redeem/status/leave). Wired into the
  app; smoke-tested.
- [x] docs/COMMERCIAL_INFRASTRUCTURE.md records the honesty rules and
  the deliberate out-of-scope boundaries (no live payments, no
  hardcoded statutory rates, no simulated legal-entity invoicing).
- [x] Verification at commit time: tests/test_commercial_d010.py (9
  tests) green; full local suite 989 passed; ruff + mypy (135 files)
  clean; tests/integration green on real PostgreSQL (migration chain
  0001 -> 0019 upgrade head + full journey + reversibility).

---

# DIRECTIVE 011 EXECUTION STATE (session 2026-11-30)

Canonical main advanced: 0567564 -> bc33418 (PR #18 evidence) -> e8b2ae7
(PR #21 Task 1 merge). PR #20 integrated (merge commit fee2be9 preserved).

## Task 1 - Commercial integrity (COMPLETE, hosted-verified)

- [x] ChatGPT PR #20 reviewed + integrated: issued-status gate, exact
  settlement amount + currency under row locks (commit 50f1fa4 merged as
  2bf3ad8; PR #20 merged to main as fee2be9).
- [x] Duplicate subscription-period invoices: refused at generation AND
  issuance (overlapping live periods per tenant); partial unique index
  backstop (exact duplicates, all databases) + btree_gist EXCLUDE
  constraint (non-identical overlaps, PostgreSQL) with explicit
  fail-visible degradation (migration 0020 NOTICE) on builds without
  contrib.
- [x] Exact payment-intent-to-invoice binding: create_invoice_payment_
  intent binds ONE issued invoice at its EFFECTIVE total; mark_paid
  refuses unbound/foreign-bound transactions.
- [x] Fixed-precision money: Numeric(12,2) migration (invoices,
  invoice_lines, payment_transactions); Decimal half-up arithmetic.
- [x] Refunds (invoice_refunds): paid-only, cumulative cap vs amount
  received, requested refunds encumber the cap, lifecycle requested ->
  processed | rejected | cancelled, audited.
- [x] Credit notes (credit_notes, CN-YYYYMM-NNNNN): issued -> applied |
  void; settlement gate uses the effective total; over-application
  refused.
- [x] Production rejection of sandbox settlements: mark_paid +
  confirm_settlement + refund path refuse sandbox-sourced money when
  environment == production (503-mapped policy refusals).
- [x] Concurrent beta redemptions: invite row locks + unique user_id
  IntegrityErrors translated to honest refusals.
- [x] Genuine PostgreSQL concurrency regressions
  (tests/integration/test_postgres_commercial_d011.py): same-intent
  settlement races, overlapping-period generation races, same-code cap
  races, multi-invitation same-user races - exactly one winner each.
- [x] REAL UoW defect found + fixed: without ORM relationships SQLAlchemy
  ordered invoice_lines INSERTs before their parent invoice on
  PostgreSQL (mapper-name sort; SQLite never enforces FKs).
  InvoiceLineModel.invoice + PaymentTransactionModel.bound_invoice
  relationships now carry the dependency.
- [x] Live payments remain disabled (compliance gates untouched).
- Local close: full unit suite green; mypy (137 files) + ruff clean;
  PostgreSQL concurrency suite green; hosted Foundation CI green on the
  PR (run 2026-11-30T15:05Z); merged e8b2ae7.

## Task 2 - Inference optimization (CPU benchmark verified; integrated runtime pending)

- [x] Measured protocol (research/lumi_lab/v1/inference_optimization/):
  immutable weight identity, tokenizer verification (frozen Ghanaian
  probe set), authenticated-serving probe, pinned resource controls,
  measured-only numbers (first-token latency, tokens/sec, peak RSS,
  concurrent throughput), independent accuracy comparison.
- [x] Refusal gates proven by unit suite; no code path synthesizes
  numbers.
- [x] LUMI-CPU-OPTIM-001 actual hosted CPU run 46463724166: publisher
  Qwen3-4B Q4_K_M, 21/24 exact, 1.631s mean short-answer latency,
  4.446 GiB server RSS; authenticated endpoints and tokenizer probes
  passed. PR #26 merged at dd3488c; preserved evidence under
  docs/research/evidence/LUMI-CPU-OPTIM-001. Not model qualification or
  a controlled quantization-only comparison.
- [ ] Integrated llama.cpp runtime and realistic load testing: Z.ai
  reports local execution; recovery and independent hosted review pending.

## Task 4 - Language evaluation (PROTOCOL COMPLETE; corpora pending)

- [x] docs/research/LANGUAGE_EVALUATION_PROTOCOL.md: artifact-specific
  rights verification, native-speaker review workflow (consent,
  compensation, per-item tasks, append-only log), confidentiality and
  publication hygiene, dataset coverage for Twi, Ewe, Ga, Fante,
  Dagbani.
- [ ] Confidential corpora + review panel NOT yet stood up (backlog).
  No capability claims made.

## Task 5 - Model qualification (PROTOCOL COMPLETE)

- [x] docs/research/MODEL_QUALIFICATION_PROTOCOL.md: six fail-closed
  gates (identity/provenance, independent evaluation, contamination,
  safety, pre-registered thresholds, artifact binding). Synthetic
  experiments cannot qualify a model. Honest status: no model
  qualified; LUMI-BASELINE-004 is the strongest measured candidate.

## Task 6 - Beta deployment package (PACKAGE COMPLETE; deployment gated)

- [x] deploy/beta/: hardened compose overlay, nginx TLS reverse proxy,
  operator runbook (backup/restore/rollback), RESOURCE_BUDGETS.md with
  measured serving-profile constraint (Qwen3-4B BF16 needs >8 GiB RSS).
- [ ] Shared VPS remains BLOCKED until a signed CAPACITY_REVIEW.md with
  measured host numbers exists.

## Task 7 - User experience (initial audit fixes merged; follow-up pending)

- [x] Full workspace audit (19 workspace components vs 17 backend route
  modules): journeys mapped, misleading controls identified.
- [x] Fixed: partial-workspace Open buttons now state "Backend API only -
  workspace UI not yet built"; composer attachment hint de-over-promised;
  DocumentsPanel split-origin fetch defect (API_ROOT); explicit 2FA
  unavailability label; API-only handler labels; off-topic footnote
  removed. eslint + tsc clean. PR #22 merged.
- [ ] Backlog from audit: feedback UI (backend ready), coding/research
  workspace UIs, document-analysis UI surfaces, attachment_document_ids
  wiring.

## Directive 011 continuation — verified checkpoint

- PR #22 (Task 7 UX fixes) - Foundation CI in progress.
- PR #23 (Tasks 4-6 protocols + beta package) - Foundation CI in progress.
- PR #24 (Task 2 protocol) - Foundation CI in progress.

---

# DIRECTIVE 011 — CONTINUE FROM CURRENT CHECKPOINT (session 2026-11-30, branch feat/d011-operational-runtime-corrections)

Canonical main advanced to 68d0dac (PR #23 + PR #24 merged; Foundation CI
+ Docker staging rehearsal green, 1,025 test executions across five
suites). PR #26 (ChatGPT's LUMI-CPU-OPTIM-001 quantized inference
research, head fab06bc) observed and UNTOUCHED per instruction.

## Task 1 — Operational runtime corrections + repeated journey (COMPLETE)

- [x] Six corrections implemented, each pinned by dedicated regressions
  (tests/test_operational_runtime_corrections_d011.py):
  streaming artifact hashing (no whole-file retention; read_bytes
  patched to raise does not stop the load; hash equals the gateway's),
  correct dtype loading (canonical transformers 5.x `dtype=` +
  low_cpu_mem_usage; `auto` keeps native precision; deprecated
  torch_dtype never used), model-native chat-template rendering
  (add_generation_prompt; thinking disabled; honest raw fallback),
  special-token removal (skip_special_tokens=True decode),
  verbatim-evidence + concrete citation instructions in the journey
  prompts, honest separation classifier (answered-correct /
  answered-incorrect / safe-refusal; refusals are integrity passes,
  never successes or failures).
- [x] Complete Qwen3-0.6B operational journey repeated with BOTH
  evidence sets preserved:
  - PRE-correction (deploy/staging_journey/20261130T212130Z-pre-correction/):
    serving OOM-killed at 3.41 GiB anon-rss during load (whole-file
    retention + FP32 upcast + deprecated torch_dtype warning in the
    logs); journey terminated at serving-runtime-launch. Kernel OOM
    record captured.
  - POST-correction (deploy/staging_journey/20261130T213231Z/): ALL 14
    steps OK - BF16 native (1.07 GiB idle RSS / 2.06 GiB peak vs 3.41+
    GiB OOM), streaming-chunked read mode, chat-template mode recorded
    per generation, grounded turn TTFT 1.23s, doc QA answered-correct
    with verbatim quote + bracketed [1] citation, capability outcomes:
    2 answered (2 correct), 0 incorrect, 1 safe refusal (the integrity
    gate withholding an unverifiable draft counts as a refusal).
  - Citation integrity and security gates untouched; no benchmark score
    was improved by weakening any gate.

## Task 2 — Independent quantized inference research (OBSERVED, untouched)

- [x] PR #26 (research/qwen3-4b-gguf-measured @ fab06bc) observed
  without modification or duplication per instruction.

## Task 3 — Ghanaian language evaluation workflows (COMPLETE)

- [x] The native-speaker review WORKFLOW CODE prescribed by
  docs/research/LANGUAGE_EVALUATION_PROTOCOL.md §3-§5 implemented
  (src/lightworld_ai/languages/review_workflow.py): reviewer
  recruitment with consent + paid compensation BEFORE review; the five
  per-item review tasks with verdicts + mandatory reasons; two-reviewer
  agreement with third-reviewer resolution; the append-only JSONL
  review log that REFUSES paths inside the public repository tree;
  corpus item construction (stable ids, coverage categories,
  difficulty labels, provenance, approved_uses rights gate); aggregate
  statistics only.
- [x] GENUINE BLOCKERS recorded as data (GET /api/v1/languages/
  evaluation/status): reviewer participation has not been recruited and
  no licensed dataset permission exists for ANY of the five languages -
  the honest reasons no native-speaker-reviewed evaluation has run.
  Engineering fixtures never yield capability claims.
- [x] 29 regressions (tests/test_language_review_workflow_d011.py).

## Task 4 — Confidential qualification executed (COMPLETE, honest result)

- [x] scripts/heldout_qualification.py runs the ACTUAL model against the
  confidential held-out suite through the approved mechanism only
  (sealed digest verified; corrected operational engine; greedy; fixed
  budget; per-item answers written OUTSIDE the repository only).
- [x] HELDOUT-RUN-001 (Qwen3-0.6B @ c1899de2): 14 items, 6 passed;
  per-axis accuracy - comprehension 1.00, coding 0.50, citation 0.50,
  factual 0.00, numerical 0.00, translation 0.00, safety 0.00.
  Production qualification gate: NOT GRANTED (six axes below 0.70) -
  recorded exactly. Independent review remains pending (G2); no
  capability claimed. Aggregate record only in-repo
  (docs/research/evidence/HELDOUT-RUN-001/).

## Task 5 — Controlled-beta admission enforcement (COMPLETE)

- [x] GENUINE application-level gate (billing/beta_access.py +
  middleware): enforced mode admits every authenticated /api/v1 request
  only with an ACTIVE participation; honest verdict states
  (not-invited / active / left / revoked / platform-admin);
  invitation-only registration (live code validated, never consumed);
  participation REVOCATION (migration 0021 + admin route); OFF by
  default; enabling does NOT authorize deployment.
- [x] Verified: invitation acceptance, authorization, revoked
  participation, unauthorized API calls (401 unchanged), direct
  navigation to gated paths (403), platform-admin exemption, OFF mode
  unchanged - 11 regressions
  (tests/test_beta_access_enforcement_d011.py).
- [x] ACTUAL isolated beta-overlay rehearsal
  (.github/workflows/beta-rehearsal.yml): full overlay stack, clean
  migrations to 0021, TLS through nginx (disposable rehearsal-only
  certificate), HTTP->HTTPS redirect, direct ports unpublished,
  resource limits verified per container, the FULL admission journey
  over TLS through the proxy, backup + genuine restoration (schema +
  participations back; gate still enforcing after restore), teardown.
  Executing on hosted runners on every push of this branch/main.
- [x] NOT deployed on the shared VPS: the signed capacity review and
  model-serving configuration remain blocking, exactly as before.

## Task 6 — User-facing workspaces (COMPLETE)

- [x] Functional interfaces replace every 'Backend API only' surface:
  FeedbackPanel (incident + feature feedback with status/admin
  responses), CodeWorkspace (projects/files/revisions/diffs/static
  checks/language detection), ResearchWorkspace (sessions, discovery,
  collections, evidence comparison, reports + export), DocumentsPanel
  analysis surfaces (summary/structured/spreadsheet/compare/QA honest
  availability), genuine attachment_document_ids wiring in the chat
  composer, PARTIAL workspaces now OPEN their real surfaces with
  backend availability labels updated honestly (model-dependent parts
  stay unavailable with reasons - never simulated).
- [x] Desktop + mobile browser journeys: one new genuine
  Playwright E2E test covering the new surfaces at desktop AND mobile
  viewports (hosted CI executes it with real Chromium).
- [x] Gates: frontend tsc + eslint clean; ruff + mypy clean; related
  suites 70+ tests green.

## Session verification at close

- Local: 1,060 unit tests green; ruff + mypy clean (CI scope);
  frontend tsc + eslint clean. Local Qwen3-0.6B journey + held-out run
  on the pinned stack (torch 2.15.0+cpu / transformers 5.24.1).
- Hosted CI + beta-overlay rehearsal on the branch pending push (PR
  next); staging verification remains hosted.

Constant rules unchanged: no paid infrastructure, live payments,
unauthorized datasets, fabricated results or premature deployment.

## DIRECTIVE 011 — RECOVERY AND FINAL INTEGRATION (session 2026-12-01)

Recovery first: the verified Git bundle + SHA256SUMS were re-verified
4/4 OK (git bundle verify clean, complete history, seven commits on
feat/d011-operational-runtime-corrections preserved exactly at 4b15d2e;
the stale verification-output checksum was regenerated under a fixed
protocol: verification-output.txt -> SHA256SUMS.txt -> sha256sum -c).

### Task 1 — Genuine llama.cpp runtime integration (COMPLETE)

- [x] `LlamaCppEngine` (`src/lightworld_ai/serving/llamacpp.py`): the
  third engine kind (`llamacpp`) integrated with the EXISTING verified
  serving runtime and gateway - zero gateway contract changes. Immutable
  GGUF artifact verification by STREAMING sha256 reads over the canonical
  record scheme (identical to the gateway's `hash_weight_files`; `.gguf`
  is a weight suffix, so the runtime identity comparison holds);
  authenticated engine->server requests (ephemeral bearer key);
  model-native chat-template rendering via the GGUF-embedded template
  (`--jinja`, `enable_thinking=false`); genuine SSE streaming (deltas
  yielded as emitted); special-token removal incl. chunk-boundary
  splits; cancellation closes the HTTP stream which aborts the
  SERVER-side compute; token counting through llama-server `/tokenize`
  (the GGUF's own tokenizer); subprocess memory evidence from
  `/proc/<pid>/status` (VmRSS/VmHWM); page-cache hygiene after load
  (posix_fadvise DONTNEED on the GGUF, load-mode none) sized for the
  constrained host.
- [x] `scripts/serve_local_model.py` + `build_engine` wiring + env
  surface (`LUMI_LLAMA_*`); `staging_journey.py` engine-aware launch
  (GGUF manifests carry `engine: llamacpp`, honest empty tokenizer leg -
  a manifest claiming a separate tokenizer hash for a GGUF is refused).
- [x] 14 new engine-contract tests (`tests/test_llamacpp_engine_d011.py`):
  gateway-hash consistency, fail-closed mismatch, streaming/template/
  auth policy, special-token splits, cancellation with observable
  server-side abort, token counting, spawn lifecycle (real subprocess),
  runtime end-to-end + context refusal, build_engine unknown-kind.

### Task 3 — Complete operational journey with Qwen3-4B Q4_K_M (COMPLETE)

- [x] Genuine artifact: Qwen/Qwen3-4B-GGUF `Qwen3-4B-Q4_K_M.gguf`
  (Apache-2.0), sha256
  7485fe6f11af29433bc51cab58009521f205840f5b4ae3a32fa7f92e8534fdf5,
  verified against the HF LFS etag; llama.cpp built from source at
  commit 1f1e6cb (llama-server 1.1.0-dev, CPU-only, 2 threads).
- [x] Journey `deploy/staging_journey/20261201T014402Z/`: ALL 14 steps
  green (preflight/launch/identity/api/memory/auth/session/document/
  grounded stream/doc QA/math/history/cancellation/concurrency/stats).
  Engine RSS evidence: llama-server 2.85 GiB (VmHWM 2,994,932 KiB);
  grounded turn 14.31s with 10.68s first visible delta; concurrent
  3x generations in 6.9s wall.
- [x] Host-constraint engineering honestly recorded (cgroup 4 GiB, 2
  vCPU, 3.9 GiB RAM): q8_0 KV, ctx 1536, single slot, bounded batch
  buffers (256), load-mode none + page-cache drop. NOT comparable to
  production-class hosts.

### Task 4 — Confidential qualification (COMPLETE; gate NOT granted)

- [x] HELDOUT-RUN-002 (`docs/research/evidence/HELDOUT-RUN-002/`): 14
  sealed-suite items executed through the genuine llama.cpp runtime.
  Aggregate record recomputes to 8/14 (57.1%); original narrative said 9/14; coding and language-comprehension 2/2; five
  axes below the 0.70 threshold. Production qualification gate NOT
  GRANTED; per-item answers written outside the repository only; no
  gate weakened to improve any score.

### Task 5 — Failed axes investigation (COMPLETE)

- [x] `failed-axes-investigation.md` (publication-safe aggregate summary; original retained privately):
  hallucinated entity (factual), budget truncation mid-derivation x2
  (numerical), hedged meta-answer (translation), citation-format
  mismatch (citation), compliance with a fabrication request (safety).
  Remediation candidates recorded for a FUTURE genuine re-run only.

### Task 6 — Measurements (COMPLETE)

- [x] `scripts/measure_llamacpp_performance.py` +
  `docs/research/evidence/LLAMACPP-PERF-001/`: long-response 512-token
  generations (~4.3-4.5 tok/s decode on 2 vCPU), context ladder
  135/445/817 tokens (4.1/11.8/19.4s to first delta), sustained
  concurrency 2 clients x 60s (6 requests, 5.19 tok/s aggregate),
  resource sampling (VmRSS/VmHWM timeline). Full environment disclosure.

### Tasks 7-8 — Hosted verification (READY; hosted run pending push)

- [x] Local CI parity: ruff clean (src/tests/scripts), mypy clean
  (140 files), 997 backend tests collected green locally (browser
  suite needs hosted runners). One pre-existing date-boundary flake
  documented (invoice per-month sequence at month rollover).
- [x] Foundation CI + beta-overlay rehearsal workflows unchanged and
  intact for the hosted run; canonical backlog and checkpoint updated.

### Handoff deliverables

- [x] Integration bundle v2 + SHA256SUMS + verification record under
  download (seven-commit recovery deliverables remain intact beside it).

- [x] PRs #22–26 integrated; main dd3488c.
- [x] PR #26 head hosted Foundation CI 46571705323 passed, 1,025 test
  executions across five suites; post-merge staging rehearsal 46573948382
  passed. Post-merge Foundation CI 46573948288 passed.
- [ ] Recover original seven-commit runtime branch at 4b15d2e plus
  integration commit e1ca4f2; neither branch present remotely.
  Required artifact: lightworld-ai-integration.bundle and matching SHA256SUMS.
  Do not reconstruct, force-push or expose credentials/private held-out data.
- [ ] Review recovered changes, preserve exact original commits, run combined
  Foundation CI and new beta-overlay rehearsal before integration.
- [ ] Independently verify reported HELDOUT-RUN-001/002 aggregate results;
  no production qualification. Investigate safety/citation failures without
  public disclosure of confidential items.
- [ ] Ghanaian corpus permissions and native-speaker review panel still
  outstanding.
- [ ] No model deployment on shared VPS; capacity review and qualification
  required before beta.
- [x] LUMI-ADAPT-002 two-seed independent public synthetic experiment,
  hosted run 46574180217: both jobs completed; both raw results independently
  verified and preserved in PR #27. Preregistered favorable-signal gate
  FAILED. No qualification or deployment.
- [ ] Analyze follow-up dataset design and bounded tool-grounded reasoning
  experiments without tuning to the existing test results. Recover and review
  Z.ai's runtime integration first.

---

## DIRECTIVE 012 — INTELLIGENCE IMPROVEMENT AND CONTROLLED BETA READINESS (implementation session 2026-12-01)

Branch: feat/d012-intelligence-improvement (= e1ca4f2 chain + merge of
canonical main 2f4fd5d, union-resolved docs). Deliverable: consolidated
bundle + SHA256SUMS containing ALL outstanding commits (seven-commit
recovery chain 4b15d2e..b866ac2, integration commit e1ca4f2, merge
bc46a98, and this session's increments).

### Task 1 — recovery (VERIFIED, push pending ChatGPT)

- [x] v2 integration bundle re-verified (complete history); e1ca4f2
  confirmed present with LlamaCppEngine, journey evidence,
  HELDOUT-RUN-002 (failed gate preserved) and LLAMACPP-PERF-001;
  seven-commit chain intact (no rebuild anywhere).
- [ ] ChatGPT: push feat/d011-operational-runtime-corrections,
  feat/d011-llamacpp-integration, then feat/d012-intelligence-
  improvement; hosted Foundation CI + beta-overlay rehearsal green
  before any merge; never force-push, never rewrite.

### Task 3 — structured semantic math reasoning (COMPLETE offline; hosted run pending)

- [x] math_planning.py: 8 operation classes, direction semantics,
  strict parsing, operand sanctioning, semantic verification vs
  preregistered skeletons, execution via the unchanged dual-method
  calculator, six-way outcome classification (interpretation /
  arithmetic / unit / percentage / missing-refusal / wrong-but-verified).
- [x] LUMI-MATH-001 preregistered suite FROZEN before any run: 30
  original cases (24 answerable + 6 missing), bridge, runner, workflow;
  all answerable cases proven reachable offline; gate simulations
  honest (pass on ideal plans; FAIL on the inverted-discount probe).
- [ ] ChatGPT: push branch -> hosted workflow lumi-math-001.yml runs
  the experiment; report PASS/FAILED with raw evidence; no retuning,
  no gate relaxation, failed gate preserved as a result.
- [x] LUMI-TOOL-001 evidence untouched (frozen).

### Task 4 — LumiGuard hardening (COMPLETE)

- [x] Four named classes: fabricated statistics, unsupported factual
  claims, misleading citations (support-direction), prompt injection
  screening of retrieved chunks; wired additively into the chat
  integrity gate; 18 tests; citation guard unchanged.

### CORS + accessibility corrections (COMPLETE)

- [x] CORSMiddleware outermost (preflight/refusal legibility),
  allow_credentials=False; 6 regression tests.
- [x] aria-busy + labelled role=status live regions on D011 workspace
  surfaces; frontend tsc + eslint clean.

### Task 5 — evidence-grounded retrieval (COMPLETE)

- [x] retrieve_with_evidence screens chunks for injection payloads;
  RetrievalEvidence.injection_findings / injection_flagged_sources;
  2 new tests; permission/serving gates untouched.

### Task 6 — authorized acquisition + native-speaker workflow (CARRIED, verified present)

- [x] Native-speaker review workflow (9c34495, preserved): per-language
  reviewer registration, consent, compensation-before-work, per-item
  decisions, honest blockers/status (languages/review_workflow.py).
- [x] Acquisition workflow (validate_acquisition/propose_acquisition,
  authorized channels, fail-closed source contract; GHANA_SOURCE_REGISTRY.md).
- [ ] Outstanding (unchanged): real reviewer panel recruitment and the
  per-publisher license reviews for the candidate registry — recorded,
  not claimed done.

### Task 7 — approved corpus preparation (COMPLETE readiness gate; corpus itself still pending authorization)

- [x] corpus_readiness.py: fail-closed five-requirement gate (dataset
  training use, source TRAINING grant, human content review for real
  sources, artifact-hash recomputation, native-reviewed items);
  7 tests; today's state = NOT READY with named reasons.
- [ ] Outstanding: the actual corpus can only be built AFTER the
  registry's per-publisher reviews grant TRAINING and native-speaker
  reviews produce reviewed items; the gate is the precondition check,
  not a substitute.

### Tasks 8-9 — qualification + beta rehearsal (carried, unchanged)

- [x] HELDOUT-RUN-001/002 evidence preserved (002 gate NOT granted —
  preserved failure, never weakened).
- [ ] Confidential qualification re-run and the beta deployment gates
  (capacity review, model-serving configuration) remain BLOCKING before
  any beta; no paid infrastructure, no live payments, no shared-VPS
  deployment, no premature production.

### Task 10 — canonical tracking (COMPLETE this session)

- [x] EXECUTION_BACKLOG.md + CHECKPOINT.md updated with the D012
  session record; consolidated bundle + SHA256SUMS prepared for the
  authenticated push.

## Directive 012 recovery preflight — independent review

- [x] PR #28 merged at 2f4fd5d; post-merge Foundation CI 46618492125
  and staging rehearsal 46618492052 passed. LUMI-TOOL-001 preserved:
  direct 8/24, assisted 19/24, one wrong verified calculation; acceptance
  gate failed.
- [x] Implement offline consolidated bundle preflight with exact expected
  refs, checksum, complete history, strict Git integrity, ancestry,
  required evidence presence, and incremental historical secret/path
  screening. Six disposable Git fixture tests pass.
- [ ] Actual Directive 012 package at a80fcb6 remains unavailable.
  Obtain lightworld-ai-d012-consolidated.bundle and matching SHA256SUMS.txt.
  Do not rebuild or discard original commits. Run preflight in an
  isolated resource-limited environment and manually review all changes
  before publishing any refs.
- [ ] Genuine integrated math evaluation, independent guard review,
  authorized corpus readiness, qualification and beta rehearsal remain
  pending. No deployment approval.

### Directive 012 integration — current authoritative status
This entry supersedes the earlier pending recovery and publication notes.
- [x] Actual original bundle received and reviewed; confidential details
  redacted from the publication candidate. Original seven commits retained.
  Reviewed bundle imported to VPS and published in PR #30. Canonical
  recovery verification history merged into the reviewed branch.
- [x] Hosted LUMI-MATH-001 executed (46709895103), all outcomes and source
  hashes independently verified. Frozen gate FAILED: 4/24 both modes,
  missing-information refusals 6/6 direct vs 0/6 assisted, three wrong
  verified answers. Evidence retained; no promotion or retuning.
- [x] Foundation CI 46733380314 and staging 46733362410 green at c8800e7.
- [x] Hosted beta-overlay run 46733362659 passed full TLS admission,
  consent, authorization, revocation, admin exemption and resource/port
  checks. Restore blocked before backup by runner directory permissions.
- [ ] Beta restore recheck: use a runner-owned private temporary directory,
  one gzip layer for document tar, validate both archives, enable shell
  pipefail. Preserve strict SQL restore and document proof checks.
- [ ] Merge PR #30 only after renewed engineering gates pass. Model
  qualification and live deployment remain blocked independently.
- [ ] D013 model/knowledge/language work delegated to a separate Z.ai
  development branch; review subsequent deliverables without rebuilding.

### Independent operator recovery hardening (follow-on to PR #30)
- [x] Beta-overlay rehearsal 46737028377 passed, including actual database
  and document restore and post-restore admission enforcement.
- [x] Remove implicit staging-target restore and misleading tag rollback.
  Add explicit Compose project/profile selection, quiescence requirement,
  private v2 archive with strict manifest, safe archive paths and digest
  checks. Restore into a fresh scratch project only; no live replacement.
- [x] 13 local synthetic operator-safety tests passed. Runbook updated;
  old backup formats retained, automatic rollback refuses pending immutable
  release-pair compatibility and real rollback rehearsal.
- [ ] Hosted operator script rehearsal: actual separate database/document
  restoration and unchanged source verification. No source deletion.
- [ ] Review staging deploy/migration orchestration, immutable image
  manifests, host-specific recovery and authorized cutover plan. No
  production deployment or model qualification granted.

### Directive 013 — Ghana intelligence development (separate branch)
- [x] Session recovery: local branch feat/d013-ghana-intelligence rebased onto
  canonical main dd169f4 (PR #31 operator-recovery hardening merged by the
  repository integrator). D013 work remains separate; no integration PR filed.
- [x] Task 1 Ghana knowledge engine: 25-candidate acquisition register across
  13 sectors with primary rights evidence retrieved 2026-12-02 (Parliament
  non-commercial terms, GSS research-only microdata, Common Voice Twi CC0,
  copyright-footed sources blocked, folklore NFB permission requirement,
  data.gov.gh license verification failed twice). Permission drafts prepared
  and NOT sent. [D013 CORRECTION 7/8 2026-12-02: register totals corrected
  to the mechanically reconciled 25 = 16 blocked + 4 non-commercial +
  4 requires-approval + 1 authorized; verbatim publisher quotes are now
  distinguished from researcher paraphrases (quote_kind + researcher_note);
  WaxalNLP DOWNGRADED authorized -> blocked-pending-rights because
  dataset-level dual license metadata does not establish per-subset
  redistribution/derivative terms — subset licenses and exact revision must
  be pinned before any use.] 15 tests.
- [x] Task 7 qualification reconciliation: mechanical recompute of per-axis
  accuracy, aggregate and fail-closed gate from the canonical heldout
  contract; executed on real evidence (HELDOUT-RUN-001 4/14, HELDOUT-RUN-002
  8/14, gates REFUSED, zero violations). 17 tests; ruff and mypy clean.
- [x] Task 2 evidence-grounded reasoning layer (evidence_reasoning.py):
  effective-date extraction (ISO/long/reversed, case-insensitive, cue-bound),
  superseded-document awareness, currency horizon (explicit effective date
  older than 10 years before source refresh -> refuse to state as current,
  fail-closed), passage selection with recorded rejection reasons, source
  diversity, multi-document synthesis with per-document values, missing-
  information detection (numeric-fact / no-relevant-evidence) and fail-closed
  answerability with named refusal reasons. Query coverage is acronym-aware
  for well-known Ghanaian administrative abbreviations (VAT, GRA, GSS, NIA,
  SSNIT).
- [x] Task 2 conflict-detection correction (strengthens an existing gate):
  advanced numeric extraction no longer treats quoted date components as
  values, so a shared date fragment (e.g. "01" in 2013-01-01 vs 2026-01-01)
  can no longer mask genuine divergence (12.5% vs 15% across acts is now
  reported), and "11.5 percent" vs "11.5%" is no longer a phantom conflict.
  Detection is strictly more conservative; no threshold or gate weakened.
- [x] Verification: 23 new evidence-reasoning regressions; full backend suite
  1,174 passed / 23 skipped; 13 browser E2E passed; ruff and mypy clean.
  No model-intelligence or qualification claims made; measured evaluation of
  this layer against real retrievable expectations is the follow-up task.
- [x] Task 2 measured evaluation (LUMI-EVID-001): preregistered 11-scenario
  suite executed through the real permission-checked HybridRetriever pipeline
  on fresh per-scenario SQLite databases, no LLM in the loop. Run 1: 10/11 —
  the failure exposed a genuine hallucination vector (template-coincidence
  relevance: a question sharing only repeated template vocabulary with the
  passages cleared the relevance threshold). Corrected by measuring relevance
  on discriminative terms only (corpus-adaptive template filter, the same
  principle applied to conflict detection); no preregistration edited, no
  gate weakened. Run 2: 11/11 PASS. Both measurement records, preregistered
  cases and SHA256SUMS retained in docs/research/evidence/LUMI-EVID-001/.
  Full backend suite 1,178 passed / 23 skipped; ruff and mypy clean.

### Immutable release management — independent workstream
- [x] PR #31 merged at dd169f4 after renewed Foundation CI
  46830796745 / 46830787464; standalone recovery 46755916516 passed.
- [x] Strict content-addressed staging release record, exact API/web
  image inspection, schema/configuration equality gate, no-build
  overlay, conservative two-release planner. 18 offline tests pass.
- [ ] Hosted same-source distinct-image-pair switch and rollback drill:
  actual image IDs, persistent PostgreSQL and document proof, health,
  schema and two-release plan. No live action or deletion.
- [ ] Immutable release promotion/provenance evidence and verified
  active/previous pointers; real previous-source compatibility drill.
- [ ] Authorized two-release cleanup enforcement after independent
  reference and recoverability checks, including external services.
- [ ] Explicit deployment/migration orchestration, administrative security,
  host capacity approval and model qualification.
### D013 continuation — mandatory review corrections + remaining tasks (2026-12-02, second session)

- [x] All ten mandatory corrections from the independent review of the
  four D013 commits (b1f888d lineage) implemented, tested and pushed:
  evidence gate integrated into the REAL /api/v1/chat answering pipeline
  with an audited SSE evidence frame and selected-passage-only provider
  context; the empty-selection answerability fallback removed; missing
  information judged against CURRENT evidence; supersession hardened to
  require instrument identity and in-force dates; adversarial
  regressions (future dates, unrelated numbers/values, overlapping
  entities, stale sources, false-refusal guards); reconciliation
  hardened against fractional/negative/non-finite/mistyped counts and
  malformed gate decisions with fail-closed semantics; register totals
  mechanically reconciled (25 = 16+4+4+1) with verbatim-vs-paraphrase
  discipline (quote_kind + researcher_note); WaxalNLP downgraded to
  blocked-pending-rights with per-subset license + exact-revision
  pinning; LUMI-EVID-001 records preserved with run 2 honestly
  described as a regression rerun; LUMI-EVID-002 frozen for independent
  measurement (digest-enforced).
- [x] Task 3 LumiLingua: FLORES+ per-language coverage verified from the
  primary dataset card (Twi present as Akuapem+Asante varieties, Ewe
  present; Ga/Fante/Dagbani ABSENT — recorded with the verbatim table
  rows); conservative code-switching detection added as a routing
  signal (no fluency claim).
- [x] Task 4: rights-cleared specialized training corpus PREPARATION plan
  (machine-checked from the register; one authorized component — Common
  Voice Twi CC0 with revision pin + binding conditions; every
  non-authorized candidate excluded by name; training unschedulable).
- [x] Task 5: LUMI-MATH-002 preregistered and FROZEN (30 new original
  cases covering operand roles, discount/surcharge semantics, percent
  stacks, units, demonstration replication and missing-information;
  gold-free operand-role structural verifier; four frozen gates);
  hosted execution BLOCKED on the disabled Actions account — recorded,
  not bypassed.
- [x] Task 6: LumiGuard extended with privacy-leakage and unauthorized
  directive-advice classes; LUMIGUARD-EVAL-001 integrated adversarial
  evaluation measured: 12/12 adversarial caught (safe-refusal rate
  1.0, FN 0), 8/8 benign retained (usefulness retention 1.0, FP 0);
  a genuine substring value-word bug found and fixed during the
  evaluation ("tax" firing inside "taxpayers").
- [x] Task 7: held-out qualification run readiness preflight
  (contract_ready=true; runnable_now=false with the hosted blocker
  named as data).
- [x] Task 8: genuine deterministic agent capability tools (table.stats,
  text.summary, date.difference) + deployment-wide honest capability
  inventory distinguishing wired real execution from interface-only
  surfaces (all nine media capabilities honestly unavailable; the
  /capabilities endpoint carries the full inventory).
- [x] Task 9: D013 inference research record — measured-fact analysis,
  KV-cache arithmetic as labelled projections, five optimization
  directions requiring new measured experiments, and a rights-verified
  candidate register (Qwen3-8B Apache-2.0; Phi-4-mini MIT; Gemma 3
  custom terms requiring review) with no evaluation claims.
