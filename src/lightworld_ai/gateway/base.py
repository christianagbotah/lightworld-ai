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


class EmbeddingProvider(ABC):
    """Provider-independent embedding interface (P1-004 hook)."""

    name: str = "abstract"

    @abstractmethod
    def embed(self, text: str) -> list[float]:
        raise NotImplementedError
