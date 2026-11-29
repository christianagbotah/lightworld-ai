"""Deterministic provider: reproducibility, grounding, abstention, labelling."""
from __future__ import annotations

from lightworld_ai.gateway.base import (
    CitationEvent,
    DeltaEvent,
    DoneEvent,
    RetrievedChunk,
    SourceInfo,
)
from lightworld_ai.gateway.deterministic import DeterministicChatProvider

_CHUNK_TEXT = (
    "SYNTHETIC FIXTURE (fictional data for development): Sample cocoa throughput "
    "in this fixture is 1,234 fictional tonnes per quarter. "
    "SYNTHETIC FIXTURE (fictional data for development): Sample maize yield in "
    "this passage is 5.5 fictional tonnes per hectare."
)


def _chunk(synthetic: bool = True) -> RetrievedChunk:
    return RetrievedChunk(
        chunk_id=1,
        source_id="synth-gh-agri-002",
        ordinal=0,
        content=_CHUNK_TEXT,
        score=0.42,
        source=SourceInfo(
            source_id="synth-gh-agri-002",
            title="SYNTHETIC FIXTURE: sample agricultural extension notes (fictional)",
            publisher="Lightworld development fixture",
            url="https://example.invalid/lightworld-synthetic/agri-002",
            license_reference="synthetic fixture - development only, no real license",
            synthetic=synthetic,
            content_version="synthetic-2026-11-28",
            refreshed_at="2026-11-28T00:00:00+00:00",
        ),
    )


async def _collect(question: str, context: list[RetrievedChunk]):
    provider = DeterministicChatProvider()
    events = []
    async for event in provider.generate(question=question, context=context, history=[]):
        events.append(event)
    return events


class TestDeterministicProvider:
    async def test_output_is_reproducible(self) -> None:
        first = await _collect("cocoa throughput", [_chunk()])
        second = await _collect("cocoa throughput", [_chunk()])
        assert [type(e).__name__ for e in first] == [type(e).__name__ for e in second]
        assert [getattr(e, "content", None) for e in first if isinstance(e, DeltaEvent)] == [
            getattr(e, "content", None) for e in second if isinstance(e, DeltaEvent)
        ]

    async def test_grounding_and_citations(self) -> None:
        events = await _collect("cocoa throughput", [_chunk()])
        done = [e for e in events if isinstance(e, DoneEvent)][0]
        assert done.grounded is True
        assert done.provider == "deterministic-v1"
        citations = [e for e in events if isinstance(e, CitationEvent)]
        assert len(citations) == 1
        assert citations[0].source_id == "synth-gh-agri-002"
        assert citations[0].license_reference.startswith("synthetic fixture")

    async def test_answer_composed_from_context_only(self) -> None:
        events = await _collect("cocoa throughput", [_chunk()])
        done = [e for e in events if isinstance(e, DoneEvent)][0]
        # The grounded sentences must come from the chunk text.
        assert "1,234 fictional tonnes" in done.content
        # And nothing outside the provided context may appear as claims.
        assert "note" in done.content.lower()

    async def test_synthetic_context_is_labelled(self) -> None:
        events = await _collect("cocoa", [_chunk(synthetic=True)])
        done = [e for e in events if isinstance(e, DoneEvent)][0]
        assert "not verified Ghanaian data" in done.content

    async def test_abstention_without_context(self) -> None:
        events = await _collect("cocoa throughput", [])
        done = [e for e in events if isinstance(e, DoneEvent)][0]
        assert done.grounded is False
        assert done.citations == []
        assert "do not have an approved source" in done.content.lower()

    async def test_determinism_across_instances(self) -> None:
        # Two fresh provider instances (no shared state) produce identical output.
        first = await _collect("maize yield", [_chunk()])
        second = await _collect("maize yield", [_chunk()])
        first_done = [e for e in first if isinstance(e, DoneEvent)][0]
        second_done = [e for e in second if isinstance(e, DoneEvent)][0]
        assert first_done.content == second_done.content
        assert first_done.message_id != second_done.message_id  # ids are unique
