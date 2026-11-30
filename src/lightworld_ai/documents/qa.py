"""Provider-backed document question answering (DIRECTIVE 009 Task 4).

The genuine connection between the wired inference runtime (the platform
chat provider - the deterministic development provider or the verified
local open-weight serving) and the DOCUMENT application workflow:

  * tenant-authorized document rows become PROVIDER CONTEXT chunks
    (verified content: the parsed, unwrapped protected text of a READY
    document owned by the requesting tenant);
  * the provider answers WITH that context (streamed events collected;
    the concatenated deltas must equal the terminal content);
  * the SAME citation guard as serving validates the answer against the
    document evidence - grounded answers cite the document, and the
    verdict is reported honestly;
  * the deterministic keyword lookup remains part of the response as
    labelled supporting evidence, never as a fabricated model answer.

No capability is simulated: when no provider is wired the QA result is
honestly unavailable (``model_qa.available`` False).
"""
from __future__ import annotations

from collections.abc import AsyncIterator

from lightworld_ai.citation_guard import enforce as enforce_citation_guard
from lightworld_ai.documents.analysis import unwrap_protected
from lightworld_ai.gateway.base import (
    ChatProvider,
    CitationEvent,
    DeltaEvent,
    DoneEvent,
    RetrievedChunk,
    SourceInfo,
)
from lightworld_ai.models import DocumentModel

# The bounded context budget for one document inside a QA turn
# (characters of verified document text handed to the provider).
MAX_DOCUMENT_CONTEXT_CHARS = 6000

QA_METHOD = "model-document-qa-v1"


def document_chunk(row: DocumentModel) -> RetrievedChunk:
    """One tenant document row as provider evidence context.

    The content is the document's VERIFIED text: the parsed protected
    text (unwrapped), bounded by the context budget. The chunk's source
    identity is the document id itself - the citation guard validates
    any answer citation against exactly this evidence.
    """
    text = unwrap_protected(row.protected_text or "")
    bounded = text[:MAX_DOCUMENT_CONTEXT_CHARS]
    return RetrievedChunk(
        chunk_id=0,
        source_id=row.id,
        ordinal=0,
        content=bounded,
        score=1.0,
        source=SourceInfo(
            source_id=row.id,
            title=row.filename,
            publisher="tenant-document-library",
            url="",
            license_reference="tenant-authorized document",
            synthetic=False,
            content_version=row.sha256[:16],
            refreshed_at=row.created_at.isoformat()
            if row.created_at
            else "",
        ),
    )


def document_kinds(rows: list[DocumentModel]) -> list[str]:
    """The REAL attachment kinds derived from verified document rows."""
    kinds: list[str] = []
    for row in rows:
        kind = (row.kind or "").strip().lower()
        if kind and kind not in kinds:
            kinds.append(kind)
    return kinds


async def answer_document_question(
    provider: ChatProvider,
    *,
    question: str,
    chunks: list[RetrievedChunk],
) -> dict[str, object]:
    """Model-powered document QA over verified tenant content.

    The provider generates with the document chunks as its evidence
    context; the citation guard validates grounding and every citation
    against exactly those chunks; the streamed deltas must equal the
    terminal content (same integrity rule as serving).
    """
    deltas: list[str] = []
    citations: list[CitationEvent] = []
    done: DoneEvent | None = None
    events: AsyncIterator[DeltaEvent | CitationEvent | DoneEvent] = (
        provider.generate(question=question, context=chunks, history=[])
    )
    async for event in events:
        if isinstance(event, DeltaEvent):
            deltas.append(event.content)
        elif isinstance(event, CitationEvent):
            citations.append(event)
        elif isinstance(event, DoneEvent):
            done = event
    if done is None:
        return {
            "method": QA_METHOD,
            "provider": provider.name,
            "available": True,
            "answer": "",
            "grounded": False,
            "citations": [],
            "violations": [
                "provider ended without a terminal done event"
            ],
            "consistent": False,
        }
    report = enforce_citation_guard(
        answer=done.content,
        provider_reported_grounded=done.grounded,
        citations=citations,
        retrieved=chunks,
    )
    consistent = "".join(deltas) == done.content
    return {
        "method": QA_METHOD,
        "provider": provider.name,
        "available": True,
        "answer": done.content,
        "grounded": bool(report.grounded),
        "citations": [
            {"source_id": c.source_id, "excerpt": c.excerpt[:200]}
            for c in report.citations
        ],
        "violations": list(report.violations)[:10]
        or ([] if consistent else ["streamed deltas do not match the terminal content"]),
        "consistent": consistent,
    }


__all__ = [
    "MAX_DOCUMENT_CONTEXT_CHARS",
    "QA_METHOD",
    "answer_document_question",
    "document_chunk",
    "document_kinds",
]
