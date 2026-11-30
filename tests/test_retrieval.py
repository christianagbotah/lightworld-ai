"""Hybrid retrieval + fail-closed permission enforcement over the registry."""
from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy.ext.asyncio import async_sessionmaker

from lightworld_ai.knowledge.retrieval import (
    HashingEmbedder,
    HybridRetriever,
    cosine,
    tokenize,
)
from lightworld_ai.models import SourceChunkModel, SourceModel


async def _make_factory(engine):  # type: ignore[no-untyped-def]
    return async_sessionmaker(engine, expire_on_commit=False)


async def _add_source(session, source_id, status, approved_uses, reviewer, text):
    embedder = HashingEmbedder()
    session.add(
        SourceModel(
            source_id=source_id,
            title=f"Source {source_id}",
            publisher="p",
            url="https://example.invalid/x",
            license_reference="reference",
            approved_uses=approved_uses,
            synthetic=False,
            status=status,
            reviewer=reviewer,
            content_version="v1",
            refreshed_at=datetime(2026, 11, 28, tzinfo=UTC),
        )
    )
    await session.flush()
    session.add(
        SourceChunkModel(
            source_id=source_id,
            ordinal=0,
            content=text,
            embedding=embedder.embed(text),
        )
    )
    await session.flush()


class TestHybridRetrieverPermissions:
    async def test_only_permissioned_sources_retrievable(self, app) -> None:  # type: ignore[no-untyped-def]
        factory = app.state.session_factory
        async with factory() as session:
            await _add_source(
                session, "approved-retrieval", "approved", ["retrieval"], "reviewer",
                "cocoa production figures for the season"
            )
            # DIRECTIVE 009 Task 2 serving gate: real (non-synthetic)
            # content serves only after an APPROVED human review.
            from lightworld_ai.knowledge.engine import review_content_version

            await review_content_version(
                session,
                source=await session.get(SourceModel, "approved-retrieval"),
                content_version="v1",
                reviewer="content-reviewer@lightworld.local",
                decision="approved",
            )
            await _add_source(
                session, "training-only", "approved", ["training"], "reviewer",
                "cocoa production figures for the season"
            )
            await _add_source(
                session, "pending-source", "pending", [], "",
                "cocoa production figures for the season"
            )
            await _add_source(
                session, "approved-no-reviewer", "approved", ["retrieval"], "",
                "cocoa production figures for the season"
            )
            await session.commit()

        retriever = HybridRetriever()
        async with factory() as session:
            results, candidates = await retriever.retrieve(session, "cocoa production")
        source_ids = {r.source_id for r in results}
        assert "approved-retrieval" in source_ids  # permitted source retrieved
        # Fail-closed: none of the unpermitted/unevidenced sources appear.
        assert not {"training-only", "pending-source", "approved-no-reviewer"} & source_ids
        # Synthetic fixtures seeded by the app fixture may legitimately match.
        # 4 test chunks + 7 seeded fixture sources x 2 chunks = 18, but the
        # pending-status source is filtered by status before candidate count
        # (the permission filter then removes training-only / no-reviewer).
        assert candidates == 17

    async def test_unreviewed_real_content_is_not_served(self, app) -> None:  # type: ignore[no-untyped-def]
        """DIRECTIVE 009 Task 2: human content review gate (fail-closed).

        Real sources without an APPROVED review for their CURRENT
        content version never serve retrieval; an approving review
        opens serving and a later rejecting review closes it again.
        """
        factory = app.state.session_factory
        async with factory() as session:
            await _add_source(
                session, "unreviewed-real", "approved", ["retrieval"], "reviewer",
                "shea butter processing standards in Tamale"
            )
            await session.commit()
        retriever = HybridRetriever()
        async with factory() as session:
            results, _ = await retriever.retrieve(session, "shea butter")
        assert all(r.source_id != "unreviewed-real" for r in results)

        from lightworld_ai.knowledge.engine import review_content_version

        async with factory() as session:
            source = await session.get(SourceModel, "unreviewed-real")
            await review_content_version(
                session,
                source=source,
                content_version=source.content_version,
                reviewer="content-reviewer@lightworld.local",
                decision="approved",
            )
            await session.commit()
        async with factory() as session:
            results, _ = await retriever.retrieve(session, "shea butter")
        assert any(r.source_id == "unreviewed-real" for r in results)

        async with factory() as session:
            source = await session.get(SourceModel, "unreviewed-real")
            await review_content_version(
                session,
                source=source,
                content_version=source.content_version,
                reviewer="content-reviewer@lightworld.local",
                decision="rejected",
                notes="provenance could not be verified",
            )
            await session.commit()
        async with factory() as session:
            results, _ = await retriever.retrieve(session, "shea butter")
        assert all(r.source_id != "unreviewed-real" for r in results)

    async def test_unpermitted_rows_are_never_returned_even_when_status_ok(self, app) -> None:  # type: None
        factory = app.state.session_factory
        async with factory() as session:
            await _add_source(
                session, "redistribution-only", "approved", ["redistribution"], "reviewer",
                "cocoa production figures for the season"
            )
            await session.commit()
        retriever = HybridRetriever()
        async with factory() as session:
            results, _ = await retriever.retrieve(session, "zebra quantum nothing")
        assert all(r.source_id != "redistribution-only" for r in results)
        # And the unpermitted source is not retrievable even with a matching query:
        async with factory() as session:
            results2, _2 = await retriever.retrieve(session, "cocoa production figures")
        assert all(r.source_id != "redistribution-only" for r in results2)


class TestRetrievalMath:
    def test_tokenize_removes_stopwords_and_lowercases(self) -> None:
        assert tokenize("The Cocoa PRODUCTION figures") == ["cocoa", "production", "figures"]

    def test_cosine_identical_vectors_is_one(self) -> None:
        embedder = HashingEmbedder()
        v = embedder.embed("cocoa production figures")
        assert cosine(v, v) == pytest_approx(1.0)

    def test_cosine_disjoint_text_is_low(self) -> None:
        embedder = HashingEmbedder()
        a = embedder.embed("cocoa production figures")
        b = embedder.embed("unrelated zebra quantum")
        assert cosine(a, b) < 0.5

    def test_embedding_deterministic(self) -> None:
        embedder = HashingEmbedder()
        assert embedder.embed("cocoa production") == embedder.embed("cocoa production")


def pytest_approx(expected: float, tol: float = 1e-6):  # type: ignore[no-untyped-def]
    class _Approx:
        def __eq__(self, other: object) -> bool:
            return abs(other - expected) < tol  # type: ignore[operator]

        def __repr__(self) -> str:
            return f"approx({expected})"

    return _Approx()
