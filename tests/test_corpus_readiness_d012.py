"""Adapter-corpus readiness gate tests (DIRECTIVE 012 Task 7).

The gate composes the EXISTING authorization contracts (fail-closed
source policy, human content review, content-addressed dataset integrity,
native-speaker review records) into one honest verdict. Today's registry
state must assess NOT READY with the specific unmet requirements named —
the gate never fabricates authorization and never upgrades a verdict.
"""
from __future__ import annotations

from lightworld_ai.models import (
    AuditEventModel,
    DatasetModel,
    KnowledgeContentReviewModel,
    SourceModel,
)
from lightworld_ai.research.corpus_readiness import (
    assess_adapter_corpus_readiness,
)
from lightworld_ai.research.datasets import register_dataset


def _source(
    *,
    source_id: str = "gss-open-data",
    synthetic: bool = False,
    uses: list[str] | None = None,
    content_version: str = "v1",
) -> SourceModel:
    return SourceModel(
        source_id=source_id,
        title="Ghana Statistical Service (fixture)",
        publisher="GSS",
        url="https://www.statsghana.gov.gh/dataset",
        license_reference="CC-BY-4.0",
        approved_uses=uses if uses is not None else ["retrieval", "training"],
        synthetic=synthetic,
        content_version=content_version,
        reviewer="platform-admin",
        status="approved",
    )


async def _register_corpus(
    session,
    *,
    dataset_id: str = "ds-adapter-corpus",
    source_id: str = "gss-open-data",
    synthetic: bool = True,
    items: list[str] | None = None,
    provenance: dict | None = None,
    permitted_uses: list[str] | None = None,
) -> None:
    base_provenance = dict(provenance or {})
    if source_id and "source_id" not in base_provenance:
        base_provenance["source_id"] = source_id
    await register_dataset(
        session,
        dataset_id=dataset_id,
        name="first adapter corpus candidate",
        version="v1",
        description="",
        license_reference="CC-BY-4.0",
        permitted_uses=permitted_uses if permitted_uses is not None else ["training"],
        items=items if items is not None else ["item one", "item two", "item three"],
        provenance=base_provenance,
        actor="operator@lightworld.local",
        synthetic=synthetic,
    )


class TestCorpusReadinessGate:
    async def test_unknown_dataset_not_ready(self, app) -> None:  # type: ignore[no-untyped-def]
        factory = app.state.session_factory
        async with factory() as session:
            report = await assess_adapter_corpus_readiness(session, "ds-missing")
        assert report.ready is False
        assert report.requirements[0].requirement == "dataset registered"
        assert report.requirements[0].met is False

    async def test_retrieval_only_source_blocks_training(self, app) -> None:  # type: ignore[no-untyped-def]
        # The canonical fail-closed rule: a source approved for retrieval
        # is never automatically usable for training. The dataset itself
        # is registered retrieval-only (registration accepts that), and
        # the readiness gate refuses on BOTH the dataset-use and the
        # source-use requirements.
        factory = app.state.session_factory
        async with factory() as session:
            session.add(_source(uses=["retrieval"]))
            await _register_corpus(session, permitted_uses=["retrieval"])
            await session.commit()
            report = await assess_adapter_corpus_readiness(
                session, "ds-adapter-corpus"
            )
        dataset_use = next(
            r for r in report.requirements
            if r.requirement == "dataset permits training use"
        )
        source_use = next(
            r for r in report.requirements
            if r.requirement == "source authorized for training"
        )
        assert dataset_use.met is False
        assert source_use.met is False
        assert report.ready is False
        assert "gss-open-data" in report.excluded_sources

    async def test_real_source_without_review_blocks(self, app) -> None:  # type: ignore[no-untyped-def]
        factory = app.state.session_factory
        async with factory() as session:
            session.add(_source(synthetic=False))
            await _register_corpus(session, synthetic=False)
            await session.commit()
            report = await assess_adapter_corpus_readiness(
                session, "ds-adapter-corpus"
            )
        review_requirement = next(
            r for r in report.requirements
            if r.requirement == "human content review approved"
        )
        assert review_requirement.met is False
        assert report.ready is False

    async def test_approved_review_satisfies_real_source(self, app) -> None:  # type: ignore[no-untyped-def]
        factory = app.state.session_factory
        async with factory() as session:
            session.add(_source(synthetic=False))
            session.add(
                KnowledgeContentReviewModel(
                    source_id="gss-open-data",
                    content_version="v1",
                    decision="approved",
                    reviewer="content-reviewer-1",
                )
            )
            await _register_corpus(session, synthetic=False)
            await session.commit()
            report = await assess_adapter_corpus_readiness(
                session, "ds-adapter-corpus"
            )
        review_requirement = next(
            r for r in report.requirements
            if r.requirement == "human content review approved"
        )
        assert review_requirement.met is True

    async def test_missing_native_review_keeps_not_ready(self, app) -> None:  # type: ignore[no-untyped-def]
        # Everything else authorized, but no native-speaker-reviewed items:
        # engineering fixtures alone never qualify a language corpus.
        factory = app.state.session_factory
        async with factory() as session:
            session.add(_source(synthetic=True))
            await _register_corpus(
                session,
                synthetic=True,
                items=["fixture item one", "fixture item two"],
            )
            await session.commit()
            report = await assess_adapter_corpus_readiness(
                session, "ds-adapter-corpus"
            )
        native = next(
            r for r in report.requirements
            if r.requirement == "native-speaker reviewed items present"
        )
        assert native.met is False
        assert report.ready is False
        assert report.to_dict()["capability_claimed"] is False

    async def test_full_authorized_corpus_is_ready(self, app) -> None:  # type: ignore[no-untyped-def]
        # Synthetic fixture corpus WITH training grant, integrity intact and
        # native-review provenance recorded: the gate passes.
        factory = app.state.session_factory
        async with factory() as session:
            session.add(_source(synthetic=True))
            await _register_corpus(
                session,
                synthetic=True,
                provenance={
                    "native_reviewed_item_ids": ["lang-ew-001", "lang-tw-002"]
                },
            )
            await session.commit()
            report = await assess_adapter_corpus_readiness(
                session, "ds-adapter-corpus"
            )
        assert report.ready is True
        assert all(r.met for r in report.requirements)
        assert report.excluded_sources == []

    async def test_manifest_drift_fails_integrity(self, app) -> None:  # type: ignore[no-untyped-def]
        # Tamper with the stored manifest: the artifact hash no longer
        # matches and the gate must fail closed.
        factory = app.state.session_factory
        async with factory() as session:
            session.add(_source(synthetic=True))
            await _register_corpus(session, synthetic=True)
            await session.commit()
        async with factory() as session:
            from sqlalchemy import select

            dataset = (
                await session.execute(
                    select(DatasetModel).where(
                        DatasetModel.dataset_id == "ds-adapter-corpus"
                    )
                )
            ).scalar_one()
            dataset.content_manifest = [
                {"ordinal": 0, "sha256": "0" * 64, "length": 8},
                *dataset.content_manifest[1:],
            ]
            session.add(
                AuditEventModel(
                    actor="test",
                    action="test.manifest_drift",
                    detail={"dataset_id": "ds-adapter-corpus"},
                )
            )
            await session.commit()
        async with factory() as session:
            report = await assess_adapter_corpus_readiness(
                session, "ds-adapter-corpus"
            )
        integrity = next(
            r for r in report.requirements
            if r.requirement == "dataset integrity verified"
        )
        assert integrity.met is False
        assert "mismatch" in integrity.detail
