"""Deterministic offline chat provider.

Properties required by tests and CI (no network, no randomness):
  * identical inputs produce identical outputs byte-for-byte;
  * answers are composed strictly from retrieved approved chunks;
  * citations reference only chunks actually used;
  * explicit abstention when no approved context exists;
  * synthetic context is always labelled as synthetic in the answer.
"""
from __future__ import annotations

import re
import uuid
from collections.abc import AsyncIterator

from lightworld_ai.gateway.base import (
    ChatProvider,
    CitationEvent,
    DeltaEvent,
    DoneEvent,
    RetrievedChunk,
    RuntimeAttestation,
)
from lightworld_ai.text_contract import ABSTENTION_TEMPLATE, SYNTHETIC_CAUTION

_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+")
_TOKEN = re.compile(r"[\w']+", re.UNICODE)

# Content-term overlap only: pure function-word overlap ("the", "is", ...) is
# NOT evidence. Sentences that overlap the query on stopwords alone are
# treated as non-matching, which keeps grounding honest and forces
# abstention when no approved passage discusses the question's content.
_STOPWORDS = frozenset(
    {
        "a", "an", "and", "are", "as", "at", "be", "by", "for", "from",
        "has", "he", "in", "is", "it", "its", "of", "on", "or", "that",
        "the", "to", "was", "were", "will", "with", "what", "which", "who",
        "whom", "when", "where", "why", "how", "this", "these", "those",
        "does", "did", "do", "about", "say", "says", "said",
    }
)

_ABSTAIN_TEMPLATE = ABSTENTION_TEMPLATE


def _tokens(text: str) -> list[str]:
    return [t.lower() for t in _TOKEN.findall(text)]


def _content_tokens(text: str) -> list[str]:
    return [t for t in _tokens(text) if t not in _STOPWORDS]


def _sentences(text: str) -> list[str]:
    parts = [s.strip() for s in _SENTENCE_SPLIT.split(text) if s.strip()]
    return parts


def _sentence_score(sentence: str, query_terms: set[str]) -> tuple[float, int]:
    """Overlap of the sentence's CONTENT terms with the query's content terms."""
    terms = _content_tokens(sentence)
    if not terms or not query_terms:
        return (0.0, 0)
    overlap = sum(1 for t in terms if t in query_terms)
    return (overlap / len(terms), len(terms))


def _select_passages(
    chunks: list[RetrievedChunk], question: str, max_sentences_per_chunk: int = 2
) -> list[tuple[RetrievedChunk, list[str]]]:
    """Deterministically select the best sentences per chunk.

    Ties break by earlier sentence index, then by chunk score, then by
    chunk_id - fully reproducible.
    """
    query_terms = set(_content_tokens(question))
    selected: list[tuple[RetrievedChunk, list[str]]] = []
    for chunk in chunks:
        scored = [
            (index, _sentence_score(sentence, query_terms), sentence)
            for index, sentence in enumerate(_sentences(chunk.content))
        ]
        ranked = sorted(
            scored,
            key=lambda item: (-item[1][0], item[0]),
        )
        chosen = [
            sentence
            for _, (score, _), sentence in ranked[:max_sentences_per_chunk]
            if score > 0.0
        ]
        if chosen:
            selected.append((chunk, chosen))
    return selected


class DeterministicChatProvider(ChatProvider):
    """Composes grounded answers from approved retrieved chunks only."""

    name = "deterministic-v1"

    def attestation(self) -> RuntimeAttestation:
        return _RUNTIME_ATTESTATION

    def __init__(self, max_sentences_per_chunk: int = 2) -> None:
        self._max_sentences = max_sentences_per_chunk

    def compose(
        self, question: str, context: list[RetrievedChunk]
    ) -> tuple[str, bool, list[tuple[RetrievedChunk, list[str]]]]:
        """Build the full answer text deterministically.

        Returns (answer, grounded, evidence) where evidence is the list of
        (chunk, supporting_sentences) pairs the answer is composed from.
        Grounded is derived from ACTUAL EVIDENCE USAGE: at least one passage
        sentence overlapping the query. The mere existence of retrieved
        context never yields grounded=True (P0-C correction).
        """
        selected = _select_passages(context, question, self._max_sentences)
        if not selected:
            return _ABSTAIN_TEMPLATE, False, []

        passages: list[str] = []
        for _chunk, sentences in selected:
            for sentence in sentences:
                passages.append(sentence)
        answer = "Based on approved sources: " + " ".join(passages)
        if any(chunk.source.synthetic for chunk, _ in selected):
            answer = answer + " " + SYNTHETIC_CAUTION
        return answer, True, selected

    async def generate(
        self,
        question: str,
        context: list[RetrievedChunk],
        history: list[tuple[str, str]],
    ) -> AsyncIterator[DeltaEvent | CitationEvent | DoneEvent]:
        answer, grounded, selected = self.compose(question, context)
        message_id = str(uuid.uuid4())

        citations: list[CitationEvent] = []
        if grounded:
            # P0-C: citations map ONLY to the passages that actually
            # contributed supporting sentences; the excerpt is the exact
            # supporting text drawn from the retrieved chunk.
            for chunk, sentences in selected:
                citations.append(
                    CitationEvent(
                        index=len(citations) + 1,
                        source_id=chunk.source_id,
                        title=chunk.source.title,
                        publisher=chunk.source.publisher,
                        url=chunk.source.url,
                        license_reference=chunk.source.license_reference,
                        synthetic=chunk.source.synthetic,
                        excerpt=(" ".join(sentences))[:240],
                        score=round(chunk.score, 4),
                        content_version=chunk.source.content_version,
                        refreshed_at=chunk.source.refreshed_at,
                    )
                )

        # Stream word-by-word. DIRECTIVE 004-C: the fragments concatenate
        # EXACTLY to the terminal answer content (no trailing padding), so
        # the streamed/persisted/final contents are byte-identical.
        words = [w for w in answer.split(" ") if w]
        for i, word in enumerate(words):
            yield DeltaEvent(content=word + (" " if i < len(words) - 1 else ""))

        for citation in citations:
            yield citation

        yield DoneEvent(
            message_id=message_id,
            content=answer,
            grounded=grounded,
            provider=self.name,
            citations=citations,
        )


def _implementation_sha256() -> str:
    """sha256 of this module's source: verifiable offline."""
    import hashlib
    from pathlib import Path

    return hashlib.sha256(Path(__file__).read_bytes()).hexdigest()


_RUNTIME_ATTESTATION = RuntimeAttestation(
    identity="deterministic-v1",
    implementation_sha256=_implementation_sha256(),
    kind="deterministic-rules",
    version="1.0.0",
    tokenizer="regex-whitespace-v1",
)


# The deterministic provider's own runtime attestation (DIRECTIVE 004-A):
# evaluation runs executed by this provider can ONLY be bound to a model
# record that declares runtime_identity="deterministic-v1" and carries this
# exact implementation hash - never to unrelated registered weights.
def deterministic_attestation() -> RuntimeAttestation:
    return _RUNTIME_ATTESTATION
