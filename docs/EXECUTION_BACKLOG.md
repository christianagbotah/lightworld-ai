# Execution backlog

Status: [x] done; [ ] open. Work in priority order, continue unblocked tasks within each active session, record evidence in CHECKPOINT.md. Separate research, product and deployment gates.

## P0 — Foundation
- [x] Define project mission, preliminary architecture and execution workflow.
- [x] Establish source permission contract with fail-closed tests.
- [ ] Establish pinned dependencies, reproducible dev environment, CI for backend/frontend, lint, typecheck, migration and dependency/security scans.
- [ ] Define threat model, ADRs, model/data license policy, cost controls, privacy and retention plan.
- [ ] Implement FastAPI health/readiness, config validation, structured errors, request IDs, test fixtures; PostgreSQL schema and migrations.
- [ ] Build accessible responsive web shell: chat, history, settings, source panel, onboarding, mobile layout and empty/error states.

## P1 — Ghana knowledge and research
- [ ] Register candidate official sources: GSS, BoG, GRA, Parliament, GES, NaCCA, Ministry of Finance, GHS, MoFA, GPHA, GhanaNLP; verify exact URLs, access and permitted uses.
- [ ] Build source review/admin workflow, licenses and separate retrieval/training rights.
- [ ] Implement import adapters, checksums, provenance, dated versions, deduplication, parsing, quarantine and scheduled refresh design.
- [ ] Implement lexical/vector retrieval, hybrid ranking, grounded generation, citation validation, source freshness and abstention.
- [ ] Build synthetic fixtures only until source permissions verified; create reviewed benchmark covering Ghana facts, laws, economic calculations, local context, dialects and safety.
- [ ] Evaluate corpus coverage across all sectors: education, agriculture, health, finance, tax, law, public administration, logistics/customs, construction, engineering, energy, mining, culture, religion, tourism, employment, real estate, commerce and telecoms.

## P2 — Model research and training
- [ ] Compare candidate commercially usable open-weight 4B–8B models; verify licenses, memory requirements, quality, throughput and costs.
- [ ] Create model registry and reproducible training/evaluation manifests; immutable dataset hashes, train/validation/test separation, contamination checks.
- [ ] Benchmark baseline on held-out Ghana tasks, multilingual English/Twi/Ewe/Ga, general reasoning, code and safety; use human reviewers and report uncertainty.
- [ ] Curate rights-cleared training data, document quality and representativeness, native-speaker review and dataset cards.
- [ ] Prototype adapter training on approved GPU budget or available local hardware; record metrics, actual resource usage and artifacts.
- [ ] Compare base vs adaptation; promote only with predefined accuracy, citation, safety, regression and latency thresholds; add rollback.
- [ ] Research additional Ghanaian languages, speech and eventual independent tokenizer/pretraining.

## P3 — Commercial chat and platform
- [ ] Implement provider-independent streaming chat gateway with deterministic fake provider, open-weight adapter, cancellation, budgets and observability.
- [ ] Auth, account recovery, tenant isolation, conversation CRUD, export/delete, document uploads, malware and prompt injection defenses.
- [ ] Admin portal for source/model approval, users, usage, quotas, evaluation and audit logs.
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
