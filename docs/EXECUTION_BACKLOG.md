# Execution backlog

Status: [x] done; [ ] open. Work in priority order, continue unblocked tasks within each active session, record evidence in CHECKPOINT.md. Separate research, product and deployment gates.

## P0 — Foundation
- [x] Define project mission, preliminary architecture and execution workflow.
- [x] Establish source permission contract with fail-closed tests.
- [x] Establish pinned dependencies, reproducible dev environment, CI for backend/frontend, lint, typecheck, migration and dependency/security scans. (Evidence: 2026-11-29 - requirements.txt pins audited clean by pip-audit; CI workflow extended with real-PostgreSQL service; ruff+mypy gates; see docs/DEPENDENCIES.md)
- [x] Define threat model, ADRs, model/data license policy, cost controls, privacy and retention plan. (Evidence: docs/THREAT_MODEL.md, docs/ADR/0001-0002, docs/SYNTHETIC_FIXTURES.md; license policy remains the fail-closed source contract; privacy/retention noted as open P3 items)
- [x] Implement FastAPI health/readiness, config validation, structured errors, request IDs, test fixtures; PostgreSQL schema and migrations. (Evidence: alembic 0001_initial + integration tests; 55 pytest green)
- [x] Build accessible responsive web shell: chat, history, settings, source panel, onboarding, mobile layout and empty/error states. (Evidence: frontend/ Next.js 15, tsc/eslint clean; SSE chat with citations; E2E contract test)

## P1 — Ghana knowledge and research
- [ ] Register candidate official sources: GSS, BoG, GRA, Parliament, GES, NaCCA, Ministry of Finance, GHS, MoFA, GPHA, GhanaNLP; verify exact URLs, access and permitted uses.
- [ ] Build source review/admin workflow, licenses and separate retrieval/training rights. [PARTIAL 2026-11-29: admin register/approve/deny workflow live with the canonical fail-closed contract and audit events; formal review board process pending.]
- [ ] Implement import adapters, checksums, provenance, dated versions, deduplication, parsing, quarantine and scheduled refresh design. [PARTIAL 2026-11-29 (P1-002): dataset registry with content-addressed manifests (per-item sha256 + artifact hash), versioning, provenance metadata and integrity verification API live and tested; import adapters/dedup/refresh remain.]
- [ ] Implement lexical/vector retrieval, hybrid ranking, grounded generation, citation validation, source freshness and abstention. [PARTIAL 2026-11-29: hybrid lexical+hashing-vector retrieval, grounded generation with citations, abstention and synthetic labels implemented and tested on synthetic fixtures; real embeddings + pgvector + freshness decay remain.]
- [ ] Build synthetic fixtures only until source permissions verified; create reviewed benchmark covering Ghana facts, laws, economic calculations, local context, dialects and safety. [FIRST HALF DONE 2026-11-29: labelled synthetic fixture set with permission enforcement; P1-005 evaluation harness v1 (ghana-synthetic-v1) now live measuring grounding/citation/abstention/determinism with persisted runs; the reviewed Ghana-facts benchmark itself remains until verified sources.]
- [ ] Evaluate corpus coverage across all sectors: education, agriculture, health, finance, tax, law, public administration, logistics/customs, construction, engineering, energy, mining, culture, religion, tourism, employment, real estate, commerce and telecoms.

## P2 — Model research and training
- [ ] Compare candidate commercially usable open-weight 4B–8B models; verify licenses, memory requirements, quality, throughput and costs.
- [ ] Create model registry and reproducible training/evaluation manifests; immutable dataset hashes, train/validation/test separation, contamination checks. [PARTIAL 2026-11-29: model registry (weights-source provenance; refuses unevidenced 'lightworld-trained' claims), experiment manifests pinning dataset version + config + seed, immutable dataset hashes, and persisted evaluation runs with promotion gates; dataset splits and contamination checks remain.]
- [ ] Benchmark baseline on held-out Ghana tasks, multilingual English/Twi/Ewe/Ga, general reasoning, code and safety; use human reviewers and report uncertainty.
- [ ] Curate rights-cleared training data, document quality and representativeness, native-speaker review and dataset cards.
- [ ] Prototype adapter training on approved GPU budget or available local hardware; record metrics, actual resource usage and artifacts.
- [ ] Compare base vs adaptation; promote only with predefined accuracy, citation, safety, regression and latency thresholds; add rollback. [PARTIAL 2026-11-29: promotion gate mechanism live (grounded/citation/abstention/determinism thresholds, fail-closed, persisted decisions with reasons); base-vs-adaptation comparison, safety/regression/latency gates and rollback remain.]
- [ ] Research additional Ghanaian languages, speech and eventual independent tokenizer/pretraining.

## P3 — Commercial chat and platform
- [ ] Implement provider-independent streaming chat gateway with deterministic fake provider, open-weight adapter, cancellation, budgets and observability. [PARTIAL 2026-11-29: streaming SSE gateway + deterministic provider + per-user rate limit shipped and tested; open-weight adapter, cancellation, budgets and metrics remain.]
- [ ] Auth, account recovery, tenant isolation, conversation CRUD, export/delete, document uploads, malware and prompt injection defenses. [PARTIAL 2026-11-29: auth, tenant isolation, conversation CRUD and delete implemented with tests; recovery/export/uploads/defenses remain.]
- [ ] Admin portal for source/model approval, users, usage, quotas, evaluation and audit logs. [PARTIAL 2026-11-29: source approval admin API + audit trail live; UI portal, users/usage/quotas, evaluation views remain.]
- [ ] Hubtel test-mode billing, subscriptions, verified/idempotent webhooks, ledger, credits, cancellation and refunds; cost-based limits.
- [ ] Accessibility, mobile responsiveness, local currency, low-bandwidth behavior and user feedback.
- [ ] End-to-end tests, load tests, security review, backup/restore, deployment and rollback runbooks.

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
