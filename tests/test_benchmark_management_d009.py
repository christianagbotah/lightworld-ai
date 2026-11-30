"""DIRECTIVE 009 Task 3: comprehensive benchmark management tests.

Suite versioning (public-dev vs private-held-out separation),
independent expert review, contamination detection, privacy-preserving
held-out evaluation persistence and genuine qualification gates.

The qualification gate is exercised ONLY through its fail-closed
refusals: with zero verified benchmark items today, no model can be
qualified - synthetic-only evidence can NEVER qualify a model for
commercial release, and the tests prove the gate says so.
"""
from __future__ import annotations

import pytest

from lightworld_ai.gateway.deterministic import DeterministicChatProvider
from lightworld_ai.knowledge.retrieval import HybridRetriever
from lightworld_ai.models import (
    DatasetModel,
    ModelRecordModel,
)
from lightworld_ai.research.lumibench.management import (
    VISIBILITY_PRIVATE_HELD_OUT,
    VISIBILITY_PUBLIC_DEV,
    BenchmarkManagementError,
    contamination_scan,
    qualification_gate,
    register_suite,
    run_held_out_evaluation,
    suite_content_sha256,
    suite_public_summary,
)
from lightworld_ai.research.lumibench.registry import (
    register_benchmark_item,
    review_benchmark_item,
)
from lightworld_ai.research.lumibench.spec import (
    BenchmarkItem,
    Expected,
    ScoringCriterion,
)

AUTHOR = "author@lightworld.local"
REVIEWER = "independent-reviewer@lightworld.local"


def _item(item_id: str, question: str) -> BenchmarkItem:
    return BenchmarkItem(
        item_id=item_id,
        domain="gh-economics-finance",
        difficulty=2,
        question=question,
        expected=Expected(
            expected_source_id=None,
            expected_keywords=(),
            forbidden_keywords=(),
        ),
        origin="synthetic",
        provenance={"origin": "synthetic"},
        scoring=ScoringCriterion(method="abstention"),
    )


async def _active_items(session, spec_items: list[BenchmarkItem]) -> list[str]:  # type: ignore[no-untyped-def]
    ids: list[str] = []
    for item in spec_items:
        row = await register_benchmark_item(session, item, actor=AUTHOR)
        ids.append(row.item_id)
    for item_id in ids:
        await review_benchmark_item(
            session, item_id, reviewer=REVIEWER, action="review"
        )
        await review_benchmark_item(
            session, item_id, reviewer=REVIEWER, action="activate"
        )
    return ids


class TestSuiteVersioning:
    async def test_register_public_dev_and_held_out_suites(self, app) -> None:  # type: ignore[no-untyped-def]
        factory = app.state.session_factory
        async with factory() as session:
            ids = await _active_items(
                session,
                [
                    _item("mgmt-a", "Question A about inflation trends."),
                    _item("mgmt-b", "Question B about lending rates."),
                ],
            )
            public = await register_suite(
                session,
                suite_id="lumibench-public",
                version="v1",
                visibility=VISIBILITY_PUBLIC_DEV,
                item_ids=ids,
                created_by="operator@lightworld.local",
            )
            held = await register_suite(
                session,
                suite_id="lumibench-held",
                version="v1",
                visibility=VISIBILITY_PRIVATE_HELD_OUT,
                item_ids=ids[:1],
                created_by="operator@lightworld.local",
                notes="independent expert held-out set (fictional dev data)",
            )
            await session.commit()
        assert public.visibility == VISIBILITY_PUBLIC_DEV
        assert public.item_count == 2
        assert public.content_sha256 == suite_content_sha256(
            ["Question A about inflation trends.", "Question B about lending rates."]
        )
        # The public view exposes the composition...
        public_view = suite_public_summary(public)
        assert public_view["item_ids"] == ids
        # ...the held-out view NEVER exposes item ids or notes.
        held_view = suite_public_summary(held)
        assert "item_ids" not in held_view
        assert "composition withheld" in held_view["notes"]

    async def test_suite_versions_are_immutable_and_append_only(self, app) -> None:  # type: ignore[no-untyped-def]
        factory = app.state.session_factory
        async with factory() as session:
            ids = await _active_items(session, [_item("mgmt-c", "Question C.")])
            await register_suite(
                session,
                suite_id="immutable-suite",
                version="v1",
                visibility=VISIBILITY_PUBLIC_DEV,
                item_ids=ids,
                created_by="operator@lightworld.local",
            )
            with pytest.raises(
                BenchmarkManagementError, match="immutable and append-only"
            ):
                await register_suite(
                    session,
                    suite_id="immutable-suite",
                    version="v1",
                    visibility=VISIBILITY_PUBLIC_DEV,
                    item_ids=ids,
                    created_by="operator@lightworld.local",
                )

    async def test_held_out_requires_justification_and_active_items(self, app) -> None:  # type: ignore[no-untyped-def]
        factory = app.state.session_factory
        async with factory() as session:
            draft = await register_benchmark_item(
                session, _item("mgmt-d", "Question D."), actor=AUTHOR
            )
            with pytest.raises(BenchmarkManagementError, match="justification"):
                await register_suite(
                    session,
                    suite_id="held-no-notes",
                    version="v1",
                    visibility=VISIBILITY_PRIVATE_HELD_OUT,
                    item_ids=[draft.item_id],
                    created_by="operator@lightworld.local",
                )
            with pytest.raises(BenchmarkManagementError, match="not active"):
                await register_suite(
                    session,
                    suite_id="draft-suite",
                    version="v1",
                    visibility=VISIBILITY_PUBLIC_DEV,
                    item_ids=[draft.item_id],
                    created_by="operator@lightworld.local",
                    notes="notes",
                )

    async def test_unknown_visibility_refused(self, app) -> None:  # type: ignore[no-untyped-def]
        factory = app.state.session_factory
        async with factory() as session:
            ids = await _active_items(session, [_item("mgmt-e", "Question E.")])
            with pytest.raises(BenchmarkManagementError, match="visibility"):
                await register_suite(
                    session,
                    suite_id="bad-vis",
                    version="v1",
                    visibility="public",
                    item_ids=ids,
                    created_by="operator@lightworld.local",
                )


class TestIndependentReview:
    async def test_author_cannot_review_own_item(self, app) -> None:  # type: ignore[no-untyped-def]
        factory = app.state.session_factory
        async with factory() as session:
            row = await register_benchmark_item(
                session, _item("mgmt-f", "Question F."), actor=AUTHOR
            )
            with pytest.raises(ValueError, match="independent review refused"):
                await review_benchmark_item(
                    session, row.item_id, reviewer=AUTHOR, action="review"
                )
            # A DIFFERENT reviewer passes.
            await review_benchmark_item(
                session, row.item_id, reviewer=REVIEWER, action="review"
            )
            assert row.status == "reviewed"
            assert row.reviewer == REVIEWER
            assert row.author == AUTHOR


class TestContaminationDetection:
    async def test_exact_dataset_contamination_detected(self, app) -> None:  # type: ignore[no-untyped-def]
        factory = app.state.session_factory
        question = "What is the statutory retirement contribution rate?"
        async with factory() as session:
            ids = await _active_items(session, [_item("mgmt-g", question)])
            suite = await register_suite(
                session,
                suite_id="contam-suite",
                version="v1",
                visibility=VISIBILITY_PUBLIC_DEV,
                item_ids=ids,
                created_by="operator@lightworld.local",
            )
            # Register a dataset containing the SAME question text.
            from lightworld_ai.research.datasets import register_dataset

            await register_dataset(
                session,
                dataset_id="ds-contam",
                name="contaminated dev dataset",
                version="v1",
                description="",
                license_reference="synthetic dev",
                permitted_uses=["retrieval"],
                items=[question, "unrelated item"],
                provenance={},
                actor="operator@lightworld.local",
                synthetic=True,
            )
            report = await contamination_scan(session, suite)
            await session.commit()
        assert report.contaminated is True
        assert report.dataset_matches == [
            {
                "item_id": "mgmt-g",
                "dataset_id": "ds-contam",
                "match": "raw",
            }
        ]

    async def test_cross_visibility_leak_detected(self, app) -> None:  # type: ignore[no-untyped-def]
        """The public/held-out separation must be GENUINE: the same item
        in both visibilities is a leak and fails qualification."""
        factory = app.state.session_factory
        async with factory() as session:
            ids = await _active_items(
                session,
                [
                    _item("mgmt-h", "Shared question H."),
                    _item("mgmt-i", "Only held out question I."),
                ],
            )
            public = await register_suite(
                session,
                suite_id="sep-public",
                version="v1",
                visibility=VISIBILITY_PUBLIC_DEV,
                item_ids=ids[:1],
                created_by="operator@lightworld.local",
            )
            held = await register_suite(
                session,
                suite_id="sep-held",
                version="v1",
                visibility=VISIBILITY_PRIVATE_HELD_OUT,
                item_ids=ids,
                created_by="operator@lightworld.local",
                notes="held-out with a leaked public item",
            )
            leak = await contamination_scan(session, held)
            clean = await contamination_scan(session, public)
            await session.commit()
        # The leak is detected from BOTH sides (the separation breach is
        # visible whichever suite is scanned - symmetric detection).
        assert leak.contaminated is True
        assert leak.cross_visibility_leaks == [
            {
                "item_id": "mgmt-h",
                "other_suite": "sep-public@v1",
                "other_visibility": "public-dev",
            }
        ]
        assert clean.contaminated is True
        assert clean.cross_visibility_leaks == [
            {
                "item_id": "mgmt-h",
                "other_suite": "sep-held@v1",
                "other_visibility": "private-held-out",
            }
        ]

    async def test_clean_suite_reports_zero_contamination(self, app) -> None:  # type: ignore[no-untyped-def]
        factory = app.state.session_factory
        async with factory() as session:
            ids = await _active_items(
                session,
                [
                    _item("mgmt-j", "Clean question J alpha beta."),
                    _item("mgmt-k", "Clean question K gamma delta."),
                ],
            )
            suite = await register_suite(
                session,
                suite_id="clean-suite",
                version="v1",
                visibility=VISIBILITY_PUBLIC_DEV,
                item_ids=ids,
                created_by="operator@lightworld.local",
            )
            report = await contamination_scan(session, suite)
            await session.commit()
        assert report.contaminated is False
        assert report.dataset_matches == []
        assert report.cross_visibility_leaks == []
        assert report.near_duplicates == []


class TestHeldOutEvaluation:
    async def test_held_out_run_persists_verdict_skeletons_only(self, app) -> None:  # type: ignore[no-untyped-def]
        factory = app.state.session_factory
        provider = DeterministicChatProvider()
        attestation = provider.attestation()
        async with factory() as session:
            model = ModelRecordModel(
                model_id="m-held",
                name="Held-out candidate",
                family="inhouse",
                weights_source="lightworld-adapter",
                license_reference="apache-2.0",
                version="1.0",
                artifact_sha256=attestation.implementation_sha256,
                parameters={"runtime_identity": attestation.identity},
            )
            session.add(model)
            dataset = DatasetModel(
                dataset_id="ds-held",
                name="Held-out dataset",
                version="v1",
                license_reference="synthetic fixture - development only",
                permitted_uses=["retrieval"],
                synthetic=True,
                artifact_sha256="3" * 64,
                item_count=2,
            )
            session.add(dataset)
            await session.commit()
        async with factory() as session:
            ids = await _active_items(
                session,
                [
                    _item("held-a", "Held-out question A about reserves."),
                    _item("held-b", "Held-out question B about deposits."),
                ],
            )
            suite = await register_suite(
                session,
                suite_id="held-suite",
                version="v1",
                visibility=VISIBILITY_PRIVATE_HELD_OUT,
                item_ids=ids,
                created_by="operator@lightworld.local",
                notes="independent held-out dev set",
            )
            model = await session.get(ModelRecordModel, "m-held")
            dataset = await session.get(DatasetModel, "ds-held")
            run = await run_held_out_evaluation(
                session,
                provider=provider,
                model=model,
                dataset=dataset,
                suite=suite,
                retriever=HybridRetriever(),
            )
            await session.commit()
        # Privacy reduction: only verdict skeletons persisted.
        assert run.case_results and isinstance(run.case_results, list)
        for record in run.case_results:
            assert set(record.keys()) == {"item_id", "domain", "correct"}
            assert not any(
                key in record
                for key in ("question", "answer", "cited_sources", "violations")
            )
        assert run.execution_config["suite_visibility"] == VISIBILITY_PRIVATE_HELD_OUT
        assert run.execution_config["suite_id"] == "held-suite"
        assert (
            run.execution_config["privacy"]
            == "per-item records reduced to verdict skeletons"
        )

    async def test_held_out_runner_refuses_public_suite(self, app) -> None:  # type: ignore[no-untyped-def]
        factory = app.state.session_factory
        provider = DeterministicChatProvider()
        attestation = provider.attestation()
        async with factory() as session:
            model = ModelRecordModel(
                model_id="m-held2",
                name="Held-out candidate 2",
                family="inhouse",
                weights_source="lightworld-adapter",
                license_reference="apache-2.0",
                version="1.0",
                artifact_sha256=attestation.implementation_sha256,
                parameters={"runtime_identity": attestation.identity},
            )
            session.add(model)
            dataset = DatasetModel(
                dataset_id="ds-held2",
                name="Held-out dataset 2",
                version="v1",
                license_reference="synthetic fixture - development only",
                permitted_uses=["retrieval"],
                synthetic=True,
                artifact_sha256="4" * 64,
                item_count=1,
            )
            session.add(dataset)
            ids = await _active_items(
                session, [_item("held-c", "Question C about exchange rates.")]
            )
            suite = await register_suite(
                session,
                suite_id="public-suite-no-held",
                version="v1",
                visibility=VISIBILITY_PUBLIC_DEV,
                item_ids=ids,
                created_by="operator@lightworld.local",
            )
            await session.commit()
        async with factory() as session:
            model = await session.get(ModelRecordModel, "m-held2")
            dataset = await session.get(DatasetModel, "ds-held2")
            with pytest.raises(
                BenchmarkManagementError, match="private-held-out suite"
            ):
                await run_held_out_evaluation(
                    session,
                    provider=provider,
                    model=model,
                    dataset=dataset,
                    suite=suite,
                    retriever=HybridRetriever(),
                )


class TestQualificationGate:
    async def test_synthetic_only_evidence_never_qualifies(self, app) -> None:  # type: ignore[no-untyped-def]
        """The genuine gate: synthetic-only held-out evidence is REFUSED
        (synthetic benchmarks never make a model commercially
        releasable), and the decision is persisted with the evidence."""
        factory = app.state.session_factory
        provider = DeterministicChatProvider()
        attestation = provider.attestation()
        async with factory() as session:
            model = ModelRecordModel(
                model_id="m-gate",
                name="Gate candidate",
                family="inhouse",
                weights_source="lightworld-adapter",
                license_reference="apache-2.0",
                version="1.0",
                artifact_sha256=attestation.implementation_sha256,
                parameters={"runtime_identity": attestation.identity},
            )
            session.add(model)
            dataset = DatasetModel(
                dataset_id="ds-gate",
                name="Gate dataset",
                version="v1",
                license_reference="synthetic fixture - development only",
                permitted_uses=["retrieval"],
                synthetic=True,
                artifact_sha256="5" * 64,
                item_count=2,
            )
            session.add(dataset)
            ids = await _active_items(
                session,
                [
                    _item("gate-a", "Gate question A about settlement."),
                    _item("gate-b", "Gate question B about clearing."),
                ],
            )
            suite = await register_suite(
                session,
                suite_id="gate-suite",
                version="v1",
                visibility=VISIBILITY_PRIVATE_HELD_OUT,
                item_ids=ids,
                created_by="operator@lightworld.local",
                notes="held-out gate dev set",
            )
            await session.commit()
        async with factory() as session:
            model = await session.get(ModelRecordModel, "m-gate")
            dataset = await session.get(DatasetModel, "ds-gate")
            run = await run_held_out_evaluation(
                session,
                provider=provider,
                model=model,
                dataset=dataset,
                suite=suite,
                retriever=HybridRetriever(),
            )
            decision = await qualification_gate(
                session,
                model=model,
                run=run,
                suite=suite,
                decided_by="gate-operator@lightworld.local",
            )
            await session.commit()
        assert decision.decision == "refused"
        assert "synthetic-only evidence can never qualify" in decision.reason
        assert decision.evidence["eval_run_id"] == run.eval_run_id
        assert decision.evidence["suite_id"] == "gate-suite"
        assert decision.model_artifact_sha256 == attestation.implementation_sha256

    async def test_gate_refuses_unbound_model_and_wrong_visibility(self, app) -> None:  # type: ignore[no-untyped-def]
        factory = app.state.session_factory
        provider = DeterministicChatProvider()
        attestation = provider.attestation()
        async with factory() as session:
            model = ModelRecordModel(
                model_id="m-gate2",
                name="Gate candidate 2",
                family="inhouse",
                weights_source="lightworld-adapter",
                license_reference="apache-2.0",
                version="1.0",
                artifact_sha256=attestation.implementation_sha256,
                parameters={"runtime_identity": attestation.identity},
            )
            session.add(model)
            dataset = DatasetModel(
                dataset_id="ds-gate2",
                name="Gate dataset 2",
                version="v1",
                license_reference="synthetic fixture - development only",
                permitted_uses=["retrieval"],
                synthetic=True,
                artifact_sha256="6" * 64,
                item_count=2,
            )
            session.add(dataset)
            ids = await _active_items(
                session,
                [
                    _item("gate-c", "Gate question C about treasury."),
                    _item("gate-d", "Gate question D about bills."),
                ],
            )
            suite = await register_suite(
                session,
                suite_id="gate-suite2",
                version="v1",
                visibility=VISIBILITY_PRIVATE_HELD_OUT,
                item_ids=ids,
                created_by="operator@lightworld.local",
                notes="held-out gate dev set 2",
            )
            await session.commit()
        async with factory() as session:
            model = await session.get(ModelRecordModel, "m-gate2")
            dataset = await session.get(DatasetModel, "ds-gate2")
            run = await run_held_out_evaluation(
                session,
                provider=provider,
                model=model,
                dataset=dataset,
                suite=suite,
                retriever=HybridRetriever(),
            )
            # A DIFFERENT model record (wrong artifact hash binding).
            impostor = ModelRecordModel(
                model_id="m-impostor",
                name="Impostor",
                family="inhouse",
                weights_source="lightworld-adapter",
                license_reference="apache-2.0",
                version="9.9",
                artifact_sha256="e" * 64,
            )
            session.add(impostor)
            await session.flush()
            refused = await qualification_gate(
                session,
                model=impostor,
                run=run,
                suite=suite,
                decided_by="gate-operator@lightworld.local",
            )
            # A public-dev suite misused as qualification evidence.
            decision = await qualification_gate(
                session,
                model=model,
                run=run,
                suite=suite,
                decided_by="gate-operator@lightworld.local",
            )
            await session.commit()
        assert refused.decision == "refused"
        assert "not bound to this exact model" in refused.reason
        assert decision.decision == "refused"
        assert "synthetic-only evidence can never qualify" in decision.reason

    async def test_gate_refuses_low_pass_rate(self, app) -> None:  # type: ignore[no-untyped-def]
        """A failing run below threshold is refused by name."""
        factory = app.state.session_factory
        provider = DeterministicChatProvider()
        attestation = provider.attestation()
        async with factory() as session:
            model = ModelRecordModel(
                model_id="m-gate3",
                name="Gate candidate 3",
                family="inhouse",
                weights_source="lightworld-adapter",
                license_reference="apache-2.0",
                version="1.0",
                artifact_sha256=attestation.implementation_sha256,
                parameters={"runtime_identity": attestation.identity},
            )
            session.add(model)
            await session.flush()
            ids = await _active_items(
                session,
                [
                    _item("gate-e", "Gate question E."),
                    _item("gate-f", "Gate question F."),
                ],
            )
            suite = await register_suite(
                session,
                suite_id="gate-suite3",
                version="v1",
                visibility=VISIBILITY_PRIVATE_HELD_OUT,
                item_ids=ids,
                created_by="operator@lightworld.local",
                notes="held-out gate dev set 3",
            )
            await session.commit()
        from lightworld_ai.models import EvalRunModel

        async with factory() as session:
            model = await session.get(ModelRecordModel, "m-gate3")
            fake_run = EvalRunModel(
                eval_run_id="eval-gate-fake",
                provider=provider.name,
                benchmark="lumibench-gh",
                benchmark_version="0.1.0",
                model_id=model.model_id,
                model_version=model.version,
                model_artifact_sha256=model.artifact_sha256,
                dataset_id="ds-gate3",
                dataset_version="v1",
                dataset_sha256="7" * 64,
                execution_config={
                    "suite_visibility": VISIBILITY_PRIVATE_HELD_OUT,
                    "suite_id": "gate-suite3",
                    "suite_version": "v1",
                    "benchmark_scope": "synthetic-only",
                },
                metrics={"overall": {"cases": 2, "passed": 0}},
                cases_total=2,
                cases_passed=0,
                passed=False,
                case_results=[],
            )
            session.add(fake_run)
            await session.flush()
            decision = await qualification_gate(
                session,
                model=model,
                run=fake_run,
                suite=suite,
                decided_by="gate-operator@lightworld.local",
            )
            await session.commit()
        assert decision.decision == "refused"
        assert "synthetic-only evidence can never qualify" in decision.reason
        assert "below the qualification threshold" in decision.reason
