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
)

_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+")
_TOKEN = re.compile(r"[\w']+", re.UNICODE)

_SYNTHETIC_CAUTION = (
    "Note: these passages are synthetic fixtures for development and are not "
    "verified Ghanaian data."
)

_ABSTAIN_TEMPLATE = (
    "I do not have an approved source to answer that yet. "
    "No grounded answer was produced for this question."
)


def _tokens(text: str) -> list[str]:
    return [t.lower() for t in _TOKEN.findall(text)]


def _sentences(text: str) -> list[str]:
    parts = [s.strip() for s in _SENTENCE_SPLIT.split(text) if s.strip()]
    return parts


def _sentence_score(sentence: str, query_terms: set[str]) -> tuple[float, int]:
    terms = _tokens(sentence)
    if not terms:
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
    query_terms = set(_tokens(question))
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

    def __init__(self, max_sentences_per_chunk: int = 2) -> None:
        self._max_sentences = max_sentences_per_chunk

    def compose(self, question: str, context: list[RetrievedChunk]) -> tuple[str, bool]:
        """Build the full answer text deterministically."""
        selected = _select_passages(context, question, self._max_sentences)
        if not selected:
            return _ABSTAIN_TEMPLATE, False

        passages: list[str] = []
        for _chunk, sentences in selected:
            for sentence in sentences:
                passages.append(sentence)
        answer = "Based on approved sources: " + " ".join(passages)
        if any(chunk.source.synthetic for chunk, _ in selected):
            answer = answer + " " + _SYNTHETIC_CAUTION
        return answer, True

    async def generate(
        self,
        question: str,
        context: list[RetrievedChunk],
        history: list[tuple[str, str]],
    ) -> AsyncIterator[DeltaEvent | CitationEvent | DoneEvent]:
        answer, grounded = self.compose(question, context)
        message_id = str(uuid.uuid4())

        citations: list[CitationEvent] = []
        if grounded:
            seen_sources: set[str] = set()
            for chunk in context:
                if chunk.source_id in seen_sources:
                    continue
                seen_sources.add(chunk.source_id)
                citations.append(
                    CitationEvent(
                        index=len(citations) + 1,
                        source_id=chunk.source_id,
                        title=chunk.source.title,
                        publisher=chunk.source.publisher,
                        url=chunk.source.url,
                        license_reference=chunk.source.license_reference,
                        synthetic=chunk.source.synthetic,
                        excerpt=chunk.content[:240],
                        score=round(chunk.score, 4),
                        content_version=chunk.source.content_version,
                        refreshed_at=chunk.source.refreshed_at,
                    )
                )

        # Stream word-by-word; deterministic split of the composed answer.
        for word in answer.split(" "):
            if word:
                yield DeltaEvent(content=word + " ")

        for citation in citations:
            yield citation

        yield DoneEvent(
            message_id=message_id,
            content=answer,
            grounded=grounded,
            provider=self.name,
            citations=citations,
        )
