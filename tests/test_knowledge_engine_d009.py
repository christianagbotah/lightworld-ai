"""DIRECTIVE 009 Task 2: Ghana National Knowledge Engine tests.

Covers the engine facade fail-closed gates:

* sector registry validation;
* licensing + COMMERCIAL-USE review (public accessibility never implies
  a training license; training permission requires the commercial-use
  determination with rationale);
* INCREMENTAL indexing (unchanged chunks keep their rows and
  embeddings; only added/removed chunks touch the index);
* human content review records + the fail-closed serving gate;
* dataset export for authorized training (every gate enforced; splits
  binding recorded through the training-integrity module).
"""
from __future__ import annotations

import pytest
from sqlalchemy import select

from lightworld_ai.knowledge.engine import (
    GHANA_SECTORS,
    IndexDelta,
    KnowledgeEngineError,
    apply_incremental_index,
    compute_index_delta,
    content_serving_allowed,
    export_training_dataset,
    review_content_version,
    review_source,
    valid_sector,
)
from lightworld_ai.knowledge.retrieval import HashingEmbedder
from lightworld_ai.models import (
    AuditEventModel,
    DatasetModel,
    SourceChunkModel,
    SourceModel,
)


class TestSectorRegistry:
    def test_ghana_sectors_cover_the_directive_domains(self) -> None:
        for sector in (
            "education",
            "agriculture",
            "economics",
            "business",
            "law",
            "healthcare",
            "engineering",
            "taxation",
            "public-services",
            # DIRECTIVE 009 completion: the registry now covers every
            # previously requested Ghanaian industry and public service.
            "finance",
            "logistics",
            "construction",
            "mining",
            "culture",
            "religion",
            "tourism",
            "employment",
            "real-estate",
            "telecoms",
        ):
            assert sector in GHANA_SECTORS

    def test_unknown_sector_refused(self) -> None:
        with pytest.raises(KnowledgeEngineError, match="unknown Ghanaian sector"):
            valid_sector("nonexistent-sector")

    def test_empty_sector_defaults_to_general(self) -> None:
        assert valid_sector("") == "general"


async def _make_source(
    session, source_id: str = "src-a", synthetic: bool = False
) -> SourceModel:
    source = SourceModel(
        source_id=source_id,
        title=f"Source {source_id}",
        publisher="publisher",
        url=f"https://{source_id}.example.invalid/doc",
        license_reference="",
        approved_uses=[],
        synthetic=synthetic,
        status="pending",
        reviewer="",
        content_version="v1",
    )
    session.add(source)
    await session.flush()
    return source


class TestSourceReview:
    async def test_review_without_license_refused(self, app) -> None:  # type: ignore[no-untyped-def]
        factory = app.state.session_factory
        async with factory() as session:
            source = await _make_source(session)
            with pytest.raises(
                KnowledgeEngineError, match="license reference"
            ):
                await review_source(
                    session,
                    source=source,
                    reviewer="reviewer@lightworld.local",
                    approved_uses=["retrieval"],
                    license_reference="   ",
                )

    async def test_commercial_use_requires_rationale(self, app) -> None:  # type: ignore[no-untyped-def]
        factory = app.state.session_factory
        async with factory() as session:
            source = await _make_source(session)
            with pytest.raises(KnowledgeEngineError, match="rationale"):
                await review_source(
                    session,
                    source=source,
                    reviewer="reviewer@lightworld.local",
                    approved_uses=["retrieval"],
                    license_reference="CC-BY-4.0",
                    commercial_use_permitted=True,
                    commercial_use_rationale="  ",
                )

    async def test_training_requires_commercial_use_determination(
        self, app
    ) -> None:  # type: ignore[no-untyped-def]
        factory = app.state.session_factory
        async with factory() as session:
            source = await _make_source(session)
            with pytest.raises(
                KnowledgeEngineError, match="commercial-use"
            ):
                await review_source(
                    session,
                    source=source,
                    reviewer="reviewer@lightworld.local",
                    approved_uses=["retrieval", "training"],
                    license_reference="open-license",
                    commercial_use_permitted=False,
                )

    async def test_full_review_records_everything(self, app) -> None:  # type: ignore[no-untyped-def]
        factory = app.state.session_factory
        async with factory() as session:
            source = await _make_source(session, "src-review")
            await review_source(
                session,
                source=source,
                reviewer="reviewer@lightworld.local",
                approved_uses=["retrieval", "training"],
                license_reference="CC-BY-4.0 with explicit training grant",
                sector="taxation",
                commercial_use_permitted=True,
                commercial_use_rationale="license permits commercial reuse",
            )
            await session.commit()
        async with factory() as session:
            stored = await session.get(SourceModel, "src-review")
            assert stored.status == "approved"
            assert stored.sector == "taxation"
            assert stored.commercial_use_permitted is True
            assert stored.license_reviewed_by == "reviewer@lightworld.local"
            assert "training" in stored.approved_uses
        async with factory() as session:
            events = (
                (
                    await session.execute(
                        select(AuditEventModel).where(
                            AuditEventModel.action == "knowledge.source.reviewed"
                        )
                    )
                )
                .scalars()
                .all()
            )
            assert events
            assert events[-1].detail["sector"] == "taxation"
            assert events[-1].detail["commercial_use_permitted"] is True


class TestIncrementalIndexing:
    def test_delta_math(self) -> None:
        existing = ["alpha", "beta", "gamma"]
        new = ["beta", "gamma", "delta", "epsilon"]
        delta = compute_index_delta(existing, new)
        assert isinstance(delta, IndexDelta)
        assert delta.unchanged == 2  # beta, gamma kept
        assert len(delta.added) == 2  # delta, epsilon added
        assert delta.removed == 1  # alpha vanished
        assert delta.preserved_embeddings == 2

    def test_duplicate_occurrences_are_matched_one_to_one(self) -> None:
        delta = compute_index_delta(["a", "a", "b"], ["a", "b", "a", "a"])
        assert delta.kept == (0, 1, 2)
        assert delta.added == (3,)
        assert delta.removed == 0

    async def test_interleaved_new_passages_preserve_order(self, app) -> None:  # type: ignore[no-untyped-def]
        async with app.state.session_factory() as session:
            source = await _make_source(session, "src-interleaved")
            embedder = HashingEmbedder()
            await apply_incremental_index(
                session, source=source, new_chunks=["alpha", "beta"], embedder=embedder
            )
            await session.commit()
            delta = await apply_incremental_index(
                session, source=source,
                new_chunks=["new", "alpha", "middle", "beta", "alpha"], embedder=embedder
            )
            await session.flush()
            rows = (
                await session.execute(
                    select(SourceChunkModel)
                    .where(SourceChunkModel.source_id == source.source_id)
                    .order_by(SourceChunkModel.ordinal)
                )
            ).scalars().all()
            assert [row.content for row in rows] == ["new", "alpha", "middle", "beta", "alpha"]
            assert delta.unchanged == 2
            assert len(delta.added) == 3

    async def test_ingest_refresh_preserves_unchanged_passage(self, app) -> None:  # type: ignore[no-untyped-def]
        from lightworld_ai.knowledge.ingestion import ingest_document

        async with app.state.session_factory() as session:
            source = await _make_source(session, "src-refresh")
            source.status = "approved"
            source.approved_uses = ["retrieval"]
            first = "The fictional library maintains an inventory of reference books."
            old = "The sample farm recorded twenty baskets of harvested vegetables."
            new = "The experimental workshop assembled a prototype solar lantern."
            embedder = HashingEmbedder()
            for passages in ((first, old), (new, first)):
                result = await ingest_document(
                    session=session, source=source, kind="text",
                    raw="\n\n".join(passages), embedder=embedder,
                    operator="reviewer@example.com",
                )
                assert not result.quarantined
                await session.commit()
                rows = (
                    await session.execute(
                        select(SourceChunkModel)
                        .where(SourceChunkModel.source_id == source.source_id)
                        .order_by(SourceChunkModel.ordinal)
                    )
                ).scalars().all()
                assert [row.content for row in rows] == list(passages)
                if passages[0] == first:
                    original_id = rows[0].id
                else:
                    assert rows[1].id == original_id

    def test_identical_documents_keep_everything(self) -> None:
        chunks = ["one", "two", "three"]
        delta = compute_index_delta(chunks, list(chunks))
        assert delta.unchanged == 3
        assert delta.added == ()
        assert delta.removed == 0

    async def test_apply_preserves_rows_and_embeddings(self, app) -> None:  # type: ignore[no-untyped-def]
        factory = app.state.session_factory
        async with factory() as session:
            source = await _make_source(session, "src-inc")
            embedder = HashingEmbedder()
            v1 = ["first passage", "second passage", "third passage"]
            await apply_incremental_index(
                session, source=source, new_chunks=v1, embedder=embedder
            )
            await session.commit()
        async with factory() as session:
            rows = (
                (
                    await session.execute(
                        select(SourceChunkModel).where(
                            SourceChunkModel.source_id == "src-inc"
                        )
                    )
                )
                .scalars()
                .all()
            )
            assert [r.ordinal for r in rows] == [0, 1, 2]
            v1_ids = {r.content: r.id for r in rows}
            v1_embeddings = {r.content: list(r.embedding or []) for r in rows}

        # New version: keep two chunks, drop one, add one new.
        async with factory() as session:
            source = await session.get(SourceModel, "src-inc")
            v2 = ["first passage", "second passage", "fourth passage"]
            delta = await apply_incremental_index(
                session, source=source, new_chunks=v2, embedder=HashingEmbedder()
            )
            await session.commit()
        assert delta.unchanged == 2
        assert len(delta.added) == 1
        assert delta.removed == 1
        async with factory() as session:
            rows = (
                (
                    await session.execute(
                        select(SourceChunkModel).where(
                            SourceChunkModel.source_id == "src-inc"
                        )
                    )
                )
                .scalars()
                .all()
            )
            assert [r.ordinal for r in rows] == [0, 1, 2]
            contents = {r.content: r for r in rows}
            # KEPT rows keep identity + their original embedding.
            assert "first passage" in contents
            assert "second passage" in contents
            assert contents["first passage"].id == v1_ids["first passage"]
            assert contents["second passage"].id == v1_ids["second passage"]
            assert (
                list(contents["first passage"].embedding or [])
                == v1_embeddings["first passage"]
            )
            assert "third passage" not in contents
            assert "fourth passage" in contents


class TestContentReview:
    async def test_review_records_and_gates_serving(self, app) -> None:  # type: ignore[no-untyped-def]
        factory = app.state.session_factory
        async with factory() as session:
            source = await _make_source(session, "src-review2")
            assert await content_serving_allowed(session, source) is False
            await review_content_version(
                session,
                source=source,
                content_version="v1",
                reviewer="content-reviewer@lightworld.local",
                decision="approved",
            )
            await session.commit()
        async with factory() as session:
            source = await session.get(SourceModel, "src-review2")
            assert await content_serving_allowed(session, source) is True
        # A later rejecting review closes serving again.
        async with factory() as session:
            source = await session.get(SourceModel, "src-review2")
            await review_content_version(
                session,
                source=source,
                content_version="v1",
                reviewer="content-reviewer@lightworld.local",
                decision="rejected",
            )
            await session.commit()
        async with factory() as session:
            source = await session.get(SourceModel, "src-review2")
            assert await content_serving_allowed(session, source) is False

    async def test_synthetic_sources_are_exempt(self, app) -> None:  # type: ignore[no-untyped-def]
        factory = app.state.session_factory
        async with factory() as session:
            source = await _make_source(session, "src-syn", synthetic=True)
            assert await content_serving_allowed(session, source) is True

    async def test_invalid_decision_refused(self, app) -> None:  # type: ignore[no-untyped-def]
        factory = app.state.session_factory
        async with factory() as session:
            source = await _make_source(session, "src-review3")
            with pytest.raises(KnowledgeEngineError, match="decision"):
                await review_content_version(
                    session,
                    source=source,
                    content_version="v1",
                    reviewer="r",
                    decision="maybe",
                )
            with pytest.raises(KnowledgeEngineError, match="reviewer"):
                await review_content_version(
                    session,
                    source=source,
                    content_version="v1",
                    reviewer=" ",
                    decision="approved",
                )


class TestTrainingDatasetExport:
    async def _prepared_source(self, session) -> SourceModel:  # type: ignore[no-untyped-def]
        source = await _make_source(session, "src-export")
        await review_source(
            session,
            source=source,
            reviewer="reviewer@lightworld.local",
            approved_uses=["retrieval", "training"],
            license_reference="CC-BY-4.0 with training grant",
            sector="agriculture",
            commercial_use_permitted=True,
            commercial_use_rationale="license permits commercial reuse",
        )
        await apply_incremental_index(
            session,
            source=source,
            new_chunks=[
                "cocoa yield estimates per region",
                "shea nut production guidance",
                "cassava planting season advice",
                "tilapia pond stocking densities",
                "maize storage guidance for farmers",
                "cocoa disease scouting basics",
                "irrigation scheduling for vegetables",
                "poultry vaccination schedules",
                "soil sampling recommendations",
                "agroforestry intercropping guidance",
            ],
            embedder=HashingEmbedder(),
        )
        await review_content_version(
            session,
            source=source,
            content_version="v1",
            reviewer="content-reviewer@lightworld.local",
            decision="approved",
        )
        return source

    async def test_export_refused_without_any_gate(self, app) -> None:  # type: ignore[no-untyped-def]
        factory = app.state.session_factory
        async with factory() as session:
            source = await _make_source(session, "src-export2")
            with pytest.raises(KnowledgeEngineError, match="not approved"):
                await export_training_dataset(
                    session, source=source, dataset_id="ds-x", actor="a@l"
                )
            # Approve retrieval-only: no training permission.
            await review_source(
                session,
                source=source,
                reviewer="r@l",
                approved_uses=["retrieval"],
                license_reference="some-license",
            )
            with pytest.raises(KnowledgeEngineError, match="TRAINING permission"):
                await export_training_dataset(
                    session, source=source, dataset_id="ds-x", actor="a@l"
                )

    async def test_export_refused_without_commercial_use_determination(
        self, app
    ) -> None:  # type: ignore[no-untyped-def]
        factory = app.state.session_factory
        async with factory() as session:
            source = await _make_source(session, "src-export3")
            # Direct DB manipulation to carry training permission without
            # the commercial-use determination (the review workflow makes
            # this combination impossible; the export gate still checks).
            source.approved_uses = ["retrieval", "training"]
            source.status = "approved"
            source.license_reference = "license"
            source.reviewer = "r@l"
            await session.flush()
            with pytest.raises(
                KnowledgeEngineError, match="commercial-use"
            ):
                await export_training_dataset(
                    session, source=source, dataset_id="ds-y", actor="a@l"
                )

    async def test_export_refused_without_content_review(self, app) -> None:  # type: ignore[no-untyped-def]
        factory = app.state.session_factory
        async with factory() as session:
            source = await _make_source(session, "src-export4")
            await review_source(
                session,
                source=source,
                reviewer="r@l",
                approved_uses=["retrieval", "training"],
                license_reference="CC-BY-4.0",
                commercial_use_permitted=True,
                commercial_use_rationale="permits commercial reuse",
            )
            await apply_incremental_index(
                session,
                source=source,
                new_chunks=["content one", "content two"],
                embedder=HashingEmbedder(),
            )
            with pytest.raises(KnowledgeEngineError, match="human review"):
                await export_training_dataset(
                    session, source=source, dataset_id="ds-z", actor="a@l"
                )

    async def test_authorized_export_registers_dataset_with_split_binding(
        self, app
    ) -> None:  # type: ignore[no-untyped-def]
        factory = app.state.session_factory
        async with factory() as session:
            source = await self._prepared_source(session)
            export = await export_training_dataset(
                session,
                source=source,
                dataset_id="ghana-agriculture-v1",
                actor="research-ops@lightworld.local",
            )
            await session.commit()

        assert export.item_count == 10
        assert export.splits_sha256
        assert set(export.splits) == {"train", "validation", "test"}
        assert sum(len(v) for v in export.splits.values()) == 10
        async with factory() as session:
            dataset = await session.get(DatasetModel, "ghana-agriculture-v1")
            assert dataset is not None
            assert dataset.permitted_uses == ["training"]
            assert dataset.synthetic is False
            assert dataset.item_count == 10
            assert dataset.provenance["source_id"] == "src-export"
            assert (
                dataset.provenance["dataset_splits_sha256"]
                == export.splits_sha256
            )
            # The split binding is recomputable through the
            # training-integrity module (Task 1).
            from lightworld_ai.research.training.integrity import (
                splits_binding_sha256,
            )

            assert (
                splits_binding_sha256(export.splits) == export.splits_sha256
            )
        async with factory() as session:
            events = (
                (
                    await session.execute(
                        select(AuditEventModel).where(
                            AuditEventModel.action
                            == "knowledge.training_dataset_exported"
                        )
                    )
                )
                .scalars()
                .all()
            )
            assert events
            assert events[-1].detail["source_id"] == "src-export"
            assert events[-1].detail["sector"] == "agriculture"
