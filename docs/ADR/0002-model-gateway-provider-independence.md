# ADR 0002: Provider-independent model gateway (no vendor SDK)

Status: accepted (2026-11-29). Reviewers: architecture review by ChatGPT pending.

## Context

Lightworld's stated objective is genuine Ghana-focused AI technology with
progressive ownership of the model layer, explicitly not a chatbot powered by
another company's API. The architecture must therefore never couple the
application to any vendor SDK, while still allowing future self-hosted
open-weight inference or Lightworld-trained weights to be swapped in.

## Decision

1. All generation flows through `lightworld_ai.gateway.base.ChatProvider`,
   an async event-stream interface (Delta / Citation / Done events) created
   once and consumed by the API layer.
2. The **deterministic offline provider** (`deterministic-v1`) is the only
   default: no network, no randomness, byte-reproducible, grounded strictly
   on permission-checked retrieved chunks, abstains when no approved context
   exists.
3. An optional `openai-compatible` provider exists as an HTTP client to an
   OpenAI-compatible endpoint (intended for self-hosted open-weight servers
   such as vLLM). It is enabled only by explicit settings; fail-closed
   validation rejects partial configuration; tests and CI never exercise it.
4. Embeddings follow the same pattern (`EmbeddingProvider`), currently the
   deterministic `HashingEmbedder`, with real embedding providers and
   pgvector planned behind the same interface in P1-004.
5. No package in this repository imports a vendor SDK. Dependency audits
   (see docs/DEPENDENCIES.md) confirm zero vendor AI SDK dependencies.

## Consequences

- Swapping in Lightworld-trained weights later touches one adapter class,
  not the application.
- Grounding, citation, abstention and synthetic-labelling contracts are
  enforced at the gateway interface level, so any future provider inherits
  them.
- External inference (when later authorized) requires a data-transfer review
  before enabling, since user queries would leave the perimeter.
