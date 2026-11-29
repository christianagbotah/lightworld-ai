"""DIRECTIVE 005 Task 3: knowledge-engine ingestion regressions.

Covers the full ingestion pipeline:
  * document parsing (text/markdown/html) with quarantine failures,
  * deterministic chunking with the hard size cap,
  * duplicate detection (exact sha256 + shingle-Jaccard near duplicates),
  * the ingestion workflow: permission refusal (unapproved source), version
    bump, chunk replacement, provenance events, audit events, freshness
    updates, identical re-submission as no-op, quarantine of unparseable and
    fully duplicated documents (never indexed),
  * retrieval picks up newly ingested content through the fail-closed
    permission contract,
  * freshness labels and the embedding provider build gates.
"""
from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from lightworld_ai.config import Settings
from lightworld_ai.gateway.registry import build_embedding_provider
from lightworld_ai.knowledge.fixtures import synthetic_fixture_sources
from lightworld_ai.knowledge.ingestion import (
    IngestionError,
    chunk_document,
    detect_duplicates,
    freshness_label,
    ingest_document,
    next_content_version,
    parse_document,
)
from lightworld_ai.knowledge.retrieval import HashingEmbedder, HybridRetriever
from lightworld_ai.models import IngestionEventModel, SourceModel


def _fixture_source_id() -> str:
    return str(synthetic_fixture_sources()[0]["source_id"])


class TestParseDocument:
    def test_plain_text_normalizes_whitespace(self) -> None:
        report = parse_document("text", "first paragraph.\n\n\nsecond   paragraph.")
        assert report.text == "first paragraph.\n\nsecond paragraph."
        assert report.kind == "text"

    def test_html_drops_scripts_styles_and_unescapes(self) -> None:
        html = (
            "<html><body><p>Paragraph &amp; entities stay.</p>"
            "<script>bad()</script><style>.x{}</style>"
            "<div>Second block.</div></body></html>"
        )
        report = parse_document("html", html)
        assert "bad()" not in report.text
        assert ".x{}" not in report.text
        assert "Paragraph & entities stay." in report.text
        assert "Second block." in report.text

    def test_markdown_passes_through_normalized(self) -> None:
        report = parse_document("markdown", "# Heading\n\nBody text.    More.")
        assert "Heading" in report.text
        assert "Body text. More." in report.text

    def test_empty_document_is_quarantined(self) -> None:
        with pytest.raises(IngestionError, match="empty"):
            parse_document("text", "   \n\n  ")
        with pytest.raises(IngestionError, match="empty"):
            parse_document("html", "<p></p>")

    def test_oversized_document_is_refused(self) -> None:
        with pytest.raises(IngestionError, match="maximum"):
            parse_document("text", "x" * 400_001)

    def test_unsupported_kind_is_refused(self) -> None:
        with pytest.raises(IngestionError, match="unsupported"):
            parse_document("pdf", "whatever")  # type: ignore[arg-type]


class TestChunkDocument:
    def test_chunks_respect_the_size_cap(self) -> None:
        text = " ".join(f"Sentence number {i} has several words." for i in range(200))
        chunks = chunk_document(text, max_chars=400)
        assert chunks
        assert all(len(c) <= 400 for c in chunks)

    def test_short_single_text_survives(self) -> None:
        assert chunk_document("Tiny but real text.") == ["Tiny but real text."]

    def test_deterministic(self) -> None:
        text = "One sentence here. Another follows.\n\nNew paragraph now."
        assert chunk_document(text) == chunk_document(text)


class TestDuplicateDetection:
    def test_exact_duplicates_detected(self) -> None:
        base = "The cocoa throughput increased steadily across quarters."
        report = detect_duplicates([base, "Completely novel content here."], [base])
        assert report.exact_duplicates == [0]

    def test_near_duplicates_detected(self) -> None:
        # ~55 words: a single changed word leaves >80% of the 5-gram shingles
        # shared, which is the near-duplicate contract for trivially edited
        # copies of already-indexed content.
        base = (
            "The cocoa throughput increased steadily across quarters according "
            "to the recorded measurement data for the sector while the observed "
            "harvest volumes rose and the recorded transport capacity grew "
            "further in the period under review according to the notes kept "
            "by the field officers during the season for the regional office."
        )
        variant = base.replace("steadily", "rapidly")
        report = detect_duplicates([variant, "Novel text entirely."], [base])
        assert report.near_duplicates == [0]
        assert report.exact_duplicates == []

    def test_novel_text_is_not_flagged(self) -> None:
        report = detect_duplicates(
            ["Fresh content about mobile money interoperability entirely."],
            ["Cocoa throughput fixture text entirely different words."],
        )
        assert report.total == 0

    def test_within_batch_duplicates_detected(self) -> None:
        # The first occurrence is kept as novel; later identical occurrences
        # are flagged as duplicates of it.
        same = "Identical sentence appearing twice in one batch."
        report = detect_duplicates([same, same, "Different novel text."], [])
        assert report.exact_duplicates == [1]


class TestFreshnessAndVersioning:
    def test_freshness_labels(self) -> None:
        now = datetime(2026, 11, 29, tzinfo=UTC)
        assert freshness_label(None) == "never refreshed"
        assert freshness_label(now - timedelta(days=5), now) == "fresh"
        assert freshness_label(now - timedelta(days=100), now) == "aging"
        assert freshness_label(now - timedelta(days=400), now) == "stale"

    def test_content_version_bumps(self) -> None:
        assert next_content_version("v1") == "v2"
        assert next_content_version("v9") == "v10"
        with pytest.raises(IngestionError):
            next_content_version("1.2")


class TestIngestDocument:
    async def test_ingestion_requires_an_approved_retrieval_source(self) -> None:
        from tests.conftest import make_app_session

        async with make_app_session() as (_app, session):
            source = SourceModel(
                source_id="pending-source",
                title="Pending",
                publisher="Pending publisher",
                url="https://example.com",
                license_reference="reference",
                approved_uses=["retrieval"],
                synthetic=False,
                status="pending",
                content_version="v1",
            )
            session.add(source)
            await session.flush()
            with pytest.raises(IngestionError, match="not approved"):
                await ingest_document(
                    session=session,
                    source=source,
                    kind="text",
                    raw="Some content. More content follows.",
                    embedder=HashingEmbedder(),
                    operator="admin@example.com",
                )

    async def test_accepted_ingestion_versions_and_indexes(self) -> None:
        from tests.conftest import make_app_session

        async with make_app_session() as (_app, session):
            source = await session.get(SourceModel, _fixture_source_id())
            assert source is not None
            assert source.status == "approved"
            original_version = source.content_version

            outcome = await ingest_document(
                session=session,
                source=source,
                kind="text",
                raw=(
                    "Mobile money interoperability fees were reduced in the "
                    "recorded synthetic fixture. Sample transaction values "
                    "rose across the observed quarters."
                ),
                embedder=HashingEmbedder(),
                operator="admin@example.com",
            )
            await session.commit()

            assert outcome.quarantined is False
            assert outcome.chunk_count >= 1
            assert outcome.content_version != original_version
            assert source.content_version == outcome.content_version
            assert source.refreshed_at is not None
            assert source.ingested_sha256 == outcome.content_sha256

            events = (
                (
                    await session.execute(
                        IngestionEventModel.__table__.select().where(  # type: ignore[attr-defined]
                            IngestionEventModel.source_id == source.source_id
                        )
                    )
                )
                .mappings()
                .all()
            )
            accepted = [e for e in events if not e["quarantined"]]
            assert accepted, "provenance event must be recorded"
            assert accepted[0]["parser_kind"] == "text"
            assert accepted[0]["ingested_by"] == "admin@example.com"
            assert accepted[0]["chunk_count"] == outcome.chunk_count

            retriever = HybridRetriever(embedder=HashingEmbedder())
            chunks, _ = await retriever.retrieve(
                session, "mobile money interoperability fees"
            )
            assert chunks, "newly ingested content must be retrievable"

    async def test_identical_resubmission_is_a_noop(self) -> None:
        from tests.conftest import make_app_session

        async with make_app_session() as (_app, session):
            source = await session.get(SourceModel, _fixture_source_id())
            assert source is not None
            raw = (
                "Identical content submitted twice. The second submission "
                "must be recognized as a no-op."
            )
            first = await ingest_document(
                session=session,
                source=source,
                kind="text",
                raw=raw,
                embedder=HashingEmbedder(),
                operator="admin@example.com",
            )
            await session.commit()
            version_after_first = source.content_version

            second = await ingest_document(
                session=session,
                source=source,
                kind="text",
                raw=raw,
                embedder=HashingEmbedder(),
                operator="admin@example.com",
            )
            await session.commit()

            assert first.skipped is False
            assert second.skipped is True
            assert source.content_version == version_after_first

    async def test_unparseable_document_is_quarantined_not_indexed(self) -> None:
        from tests.conftest import make_app_session

        async with make_app_session() as (_app, session):
            source = await session.get(SourceModel, _fixture_source_id())
            assert source is not None
            version_before = source.content_version

            outcome = await ingest_document(
                session=session,
                source=source,
                kind="html",
                raw="<p></p>",
                embedder=HashingEmbedder(),
                operator="admin@example.com",
            )
            await session.commit()

            assert outcome.quarantined is True
            assert outcome.quarantine_reasons
            assert source.content_version == version_before

            events = (
                (
                    await session.execute(
                        IngestionEventModel.__table__.select().where(  # type: ignore[attr-defined]
                            IngestionEventModel.source_id == source.source_id
                        )
                    )
                )
                .mappings()
                .all()
            )
            quarantined = [e for e in events if e["quarantined"]]
            assert quarantined and quarantined[0]["quarantine_reasons"]

    async def test_fully_duplicated_document_is_quarantined(self) -> None:
        from tests.conftest import make_app_session

        async with make_app_session() as (_app, session):
            source = await session.get(SourceModel, _fixture_source_id())
            assert source is not None
            # Seed the source's chunks with the fixture content, then re-submit
            # the same fixture text: every chunk duplicates existing content.
            fixture = synthetic_fixture_sources()[0]
            duplicate_text = "\n\n".join(str(c) for c in fixture["chunks"])
            outcome = await ingest_document(
                session=session,
                source=source,
                kind="text",
                raw=duplicate_text,
                embedder=HashingEmbedder(),
                operator="admin@example.com",
            )
            await session.commit()
            assert outcome.quarantined is True
            assert any(
                "duplicates existing" in reason
                for reason in outcome.quarantine_reasons
            )


class TestEmbeddingProviderBuild:
    def test_default_is_offline_hashing(self) -> None:
        provider = build_embedding_provider(Settings(environment="dev"))
        assert provider.name == "hashing-128-v1"
        vec = provider.embed("sample text")
        assert isinstance(vec, list) and len(vec) == 128

    def test_external_embedding_requires_full_configuration(self) -> None:
        partial = Settings(environment="dev", embedding_provider="openai-compatible")
        with pytest.raises(ValueError, match="requires external"):
            build_embedding_provider(partial)

    def test_unverified_external_embedding_is_refused(self) -> None:
        configured = Settings(
            environment="dev",
            embedding_provider="openai-compatible",
            external_embedding_url="http://localhost:8080",
            external_embedding_key="key",
            external_embedding_model="embed-x",
        )
        with pytest.raises(ValueError, match="not independently verified"):
            build_embedding_provider(configured)

    def test_unknown_embedding_provider_is_refused(self) -> None:
        with pytest.raises(ValueError, match="unknown embedding provider"):
            build_embedding_provider(
                Settings(environment="dev", embedding_provider="mystery")
            )
