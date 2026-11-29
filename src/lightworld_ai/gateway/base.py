"""Provider-independent chat gateway interfaces.

Every chat provider (deterministic offline test provider, self-hosted
open-weight model server, or optional external HTTP provider) implements the
same async event-stream contract. The API layer never talks to a vendor SDK.

Events yielded by ``ChatProvider.generate``:
  * DeltaEvent    - a fragment of assistant text
  * CitationEvent - a source citation the answer is grounded on
  * DoneEvent     - terminal event with the full answer and grounding flag

Abstention contract: when no approved context is available the provider MUST
emit a DoneEvent with grounded=False and no citations rather than inventing
answers.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import AsyncIterator
from dataclasses import dataclass, field


@dataclass(frozen=True)
class SourceInfo:
    """Metadata carried from the approved-source registry into citations."""

    source_id: str
    title: str
    publisher: str
    url: str
    license_reference: str
    synthetic: bool
    content_version: str
    refreshed_at: str


@dataclass(frozen=True)
class RetrievedChunk:
    chunk_id: int
    source_id: str
    ordinal: int
    content: str
    score: float
    source: SourceInfo


@dataclass(frozen=True)
class DeltaEvent:
    content: str


@dataclass(frozen=True)
class CitationEvent:
    index: int
    source_id: str
    title: str
    publisher: str
    url: str
    license_reference: str
    synthetic: bool
    excerpt: str
    score: float
    content_version: str = ""
    refreshed_at: str = ""


@dataclass(frozen=True)
class DoneEvent:
    message_id: str
    content: str
    grounded: bool
    provider: str
    citations: list[CitationEvent] = field(default_factory=list)


@dataclass(frozen=True)
class RuntimeAttestation:
    """DIRECTIVE 004-A: what a provider ACTUALLY executes.

    The attestation is produced by the runtime itself (never by the caller)
    and is the ONLY trusted statement of executing identity. Evaluation runs
    bind to it: a deterministic rule engine run can never be attributed to
    unrelated registered model weights, because the registry record must
    declare this exact identity AND carry this exact implementation hash.

    Fields:
      * identity             - stable runtime identity (e.g. "deterministic-v1");
      * implementation_sha256- sha256 of the executing implementation (weights
                               artifact for real models, module source for
                               rule engines); verifiable offline;
      * kind                 - "deterministic-rules" | "open-weights" |
                               "external-http";
      * version              - runtime version;
      * tokenizer            - tokenizer identity/hash or "not-applicable".
    """

    identity: str
    implementation_sha256: str
    kind: str
    version: str
    tokenizer: str


class ChatProvider(ABC):
    """The provider-independent chat interface."""

    name: str = "abstract"

    @abstractmethod
    def generate(
        self,
        question: str,
        context: list[RetrievedChunk],
        history: list[tuple[str, str]],
    ) -> AsyncIterator[DeltaEvent | CitationEvent | DoneEvent]:
        """Yield streaming events grounded strictly on ``context``."""
        raise NotImplementedError

    def attestation(self) -> RuntimeAttestation:
        """Attest the runtime identity of what this provider executes.

        Providers MUST override this. A provider that cannot prove its
        executing artifact (empty implementation_sha256) can never be bound
        to an evaluation run (fail-closed).
        """
        raise NotImplementedError(
            f"provider {self.name} does not implement runtime attestation"
        )


class EmbeddingProvider(ABC):
    """Provider-independent embedding interface (P1-004 hook)."""

    name: str = "abstract"

    @abstractmethod
    def embed(self, text: str) -> list[float]:
        raise NotImplementedError
