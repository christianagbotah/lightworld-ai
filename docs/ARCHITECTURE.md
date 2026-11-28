# Architecture and engineering policy

## Mission and model ownership
Build a Ghana-first platform that remains useful for global questions. Phase 1 evaluates legally usable open-weight text models; Phase 2 trains and evaluates Lightworld-owned adaptations; independent pretraining is a later research track, not a launch prerequisite. Distinguish provider models, upstream weights, proprietary adapters, and Lightworld-trained weights in all claims. Never claim full knowledge of Ghana or model independence without evidence.

## System boundaries
- Next.js web workspace (mobile responsive); native clients follow a stable API.
- Python/FastAPI service, PostgreSQL, vector retrieval (pgvector initially), background jobs when justified.
- Model gateway: provider-independent interfaces for chat, embeddings, speech, image, and video. Local/offline mock for tests; no paid APIs by default. Separate training and inference from production VPS.
- Ghana knowledge pipeline: approved source registry, fetch/import, checksums, versioned immutable artifacts, parsing, chunking, indexing, retrieval, source citations and freshness.
- Models: reproducible experiment manifests, dataset versions, model cards, license checks, baseline and held-out evaluation, LoRA/QLoRA candidate adaptation, promotion gates, rollback.
- Tools: isolated file parsing and code execution; permissioned connectors; human approval for external side effects; no unrestricted shell access.
- Commercial layer: account, quotas, usage metering, subscriptions, Hubtel sandbox integration, verified webhooks, idempotency, audit trail, no payment secrets in Git.
- Security: tenant isolation, encrypted transport, secret management, rate limits, redacted logs, retention/deletion, prompt-injection testing, abuse prevention and incident response.
- Responsible AI: Ghanaian language review, sector expert validation, high-stakes limitations, visible citations and uncertainty. No reliance on AI as a substitute for qualified professional advice.
- Cost control: no paid API or GPU activation without explicit budget authorization; protect existing VPS workloads. GitHub-first builds and releases; deploy only reviewed runtime artifacts after explicit target authorization.
- Data governance: record licenses and permitted uses separately for retrieval, training and redistribution. Unknown licenses default to denied. No scraping private/personal records or bypassing access controls. Assess Ghana data protection obligations with counsel before launch.

## Acceptance evidence
Every vertical slice includes tests, migrations where applicable, security review, CI results, documentation and reproducible instructions. No training or production claims without actual evidence. Main branch is the canonical source; use feature branches and reviewable PRs.
