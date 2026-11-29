"""DIRECTIVE 004-B: production qualification regressions.

Covers:
  * production promotion is DISABLED by the platform flag (fail-closed
    default false) until genuine model weights have been independently
    evaluated against verified held-out benchmarks - even a fully passing,
    verified-scope run is refused while the flag is false;
  * with the flag enabled, production still requires a verified-only
    benchmark scope AND a verified (non-synthetic) dataset AND passing
    VERIFIED-subset metrics (typed metric schema, nested LumiBench metrics
    never cast to float);
  * synthetic-only and mixed benchmark scopes never qualify production;
  * an INVALID promotion attempt (run bound to another model / stale
    artifact) never mutates the legitimate model's status;
  * dataset versions are immutable (dataset_id re-registration refused);
  * verified (non-synthetic) dataset eligibility is derived from an
    approved non-synthetic source, never from the caller's flag;
  * deprecated datasets refuse new experiment manifests;
  * a dataset hash changed after the run blocks production at decision time.
"""
from __future__ import annotations

import uuid

from sqlalchemy import select

from lightworld_ai.models import (
    DatasetModel,
    EvalRunModel,
    ModelRecordModel,
    PromotionDecisionModel,
    SourceModel,
)
from lightworld_ai.research.datasets import register_dataset
from lightworld_ai.research.registry import (
    evaluate_gates,
    gate_metrics_for_run,
    record_experiment,
    request_promotion,
)

ITEMS = [
    "SYNTHETIC FIXTURE (fictional data for development): sample item one",
    "SYNTHETIC FIXTURE (fictional data for development): sample item two",
]


async def _runtime_model(app, model_id: str):  # type: ignore[no-untyped-def]
    from lightworld_ai.gateway.deterministic import DeterministicChatProvider

    factory = app.state.session_factory
    attestation = DeterministicChatProvider().attestation()
    async with factory() as session:
        session.add(
            ModelRecordModel(
                model_id=model_id,
                name=f"Model {model_id}",
                family="inhouse",
                weights_source="lightworld-adapter",
                license_reference="internal",
                version="1.0",
                artifact_sha256=attestation.implementation_sha256,
                parameters={"runtime_identity": attestation.identity},
            )
        )
        await session.commit()
    return model_id


async def _verified_lumibench_run(app, model_id: str, *, scope: str, passed: bool = True):  # type: ignore[no-untyped-def]
    """Insert a hypothetical run row (direct DB) with the given scope.

    Verified-scope runs cannot be produced yet (no verified benchmark items
    exist), so the row simulates the future shape: benchmark lumibench-gh
    with nested metrics and a verified subset, bound to the given model and
    to a verified dataset inserted by the caller.
    """
    run_id = f"eval-{uuid.uuid4()}"
    factory = app.state.session_factory
    async with factory() as session:
        model = await session.get(ModelRecordModel, model_id)
        session.add(
            EvalRunModel(
                eval_run_id=run_id,
                provider="deterministic-v1",
                benchmark="lumibench-gh",
                benchmark_version="0.1.0",
                model_id=model_id,
                model_version=model.version,
                model_artifact_sha256=model.artifact_sha256,
                dataset_id="ds-verified-prod",
                dataset_version="v1",
                dataset_sha256="5" * 64,
                execution_config={"benchmark_scope": scope},
                metrics={
                    "overall": {"cases": 20.0, "passed": 20.0, "accuracy": 1.0},
                    "synthetic": {},
                    "verified": {"cases": 20.0, "passed": 20.0, "accuracy": 1.0},
                    "per_domain": {},
                },
                cases_total=20,
                cases_passed=20 if passed else 10,
                passed=passed,
                case_results=[],
            )
        )
        await session.commit()
    return run_id


async def _verified_dataset(app, dataset_id: str = "ds-verified-prod"):  # type: ignore[no-untyped-def]
    factory = app.state.session_factory
    async with factory() as session:
        existing = await session.get(DatasetModel, dataset_id)
        if existing is not None:
            return dataset_id
        session.add(
            DatasetModel(
                dataset_id=dataset_id,
                name="Verified dataset",
                version="v1",
                license_reference="approved-source-license",
                permitted_uses=["retrieval"],
                synthetic=False,
                artifact_sha256="5" * 64,
                item_count=1,
            )
        )
        await session.commit()
    return dataset_id


async def _promote(app, *, model_id: str, eval_run_id: str, stage: str, flag: bool = False):  # type: ignore[no-untyped-def]
    factory = app.state.session_factory
    async with factory() as session:
        record = await request_promotion(
            session,
            model_id=model_id,
            eval_run_id=eval_run_id,
            reviewer="reviewer@example.com",
            actor="actor@example.com",
            stage=stage,
            production_promotion_enabled=flag,
        )
        await session.commit()
        return record


class TestProductionFlagDisabled:
    async def test_perfect_run_still_refused_while_flag_disabled(self, app) -> None:  # type: ignore[no-untyped-def]
        model_id = await _runtime_model(app, "m-flag")
        await _verified_dataset(app)
        run_id = await _verified_lumibench_run(app, "m-flag", scope="verified-only")

        record = await _promote(
            app, model_id=model_id, eval_run_id=run_id, stage="production", flag=False
        )
        assert record.decision == "rejected"
        assert any("production promotion is disabled" in r for r in record.reasons)

        # The platform-level refusal does NOT mutate the model's status.
        factory = app.state.session_factory
        async with factory() as session:
            model = await session.get(ModelRecordModel, model_id)
            assert model.status == "registered"

    async def test_flag_enabled_verified_scope_and_dataset_promotes(self, app) -> None:  # type: ignore[no-untyped-def]
        """The legitimate path works ONLY with the flag explicitly enabled:
        verified-only scope + verified dataset + passing verified metrics."""
        model_id = await _runtime_model(app, "m-flag-on")
        await _verified_dataset(app)
        run_id = await _verified_lumibench_run(app, "m-flag-on", scope="verified-only")

        record = await _promote(
            app, model_id=model_id, eval_run_id=run_id, stage="production", flag=True
        )
        assert record.decision == "promoted", record.reasons

        factory = app.state.session_factory
        async with factory() as session:
            model = await session.get(ModelRecordModel, model_id)
            assert model.status == "promoted"


class TestBenchmarkScopeGate:
    async def test_synthetic_only_scope_refused_production(self, app) -> None:  # type: ignore[no-untyped-def]
        model_id = await _runtime_model(app, "m-scope-syn")
        await _verified_dataset(app)
        run_id = await _verified_lumibench_run(app, "m-scope-syn", scope="synthetic-only")

        record = await _promote(
            app, model_id=model_id, eval_run_id=run_id, stage="production", flag=True
        )
        assert record.decision == "rejected"
        assert any("benchmark scope is 'synthetic-only'" in r for r in record.reasons)

    async def test_mixed_scope_refused_production(self, app) -> None:  # type: ignore[no-untyped-def]
        model_id = await _runtime_model(app, "m-scope-mixed")
        await _verified_dataset(app)
        run_id = await _verified_lumibench_run(app, "m-scope-mixed", scope="mixed")

        record = await _promote(
            app, model_id=model_id, eval_run_id=run_id, stage="production", flag=True
        )
        assert record.decision == "rejected"
        assert any("benchmark scope is 'mixed'" in r for r in record.reasons)

    async def test_dataset_hash_changed_after_run_blocks_production(self, app) -> None:  # type: ignore[no-untyped-def]
        model_id = await _runtime_model(app, "m-hash-changed")
        await _verified_dataset(app)
        run_id = await _verified_lumibench_run(app, "m-hash-changed", scope="verified-only")

        # The dataset artifact hash changes after the run was recorded.
        factory = app.state.session_factory
        async with factory() as session:
            dataset = await session.get(DatasetModel, "ds-verified-prod")
            dataset.artifact_sha256 = "6" * 64
            session.add(dataset)
            await session.commit()

        record = await _promote(
            app, model_id=model_id, eval_run_id=run_id, stage="production", flag=True
        )
        assert record.decision == "rejected"
        assert any("dataset hash changed" in r for r in record.reasons)


class TestInvalidAttemptDoesNotMutateStatus:
    async def test_cross_model_attempt_leaves_model_status_untouched(self, app) -> None:  # type: ignore[no-untyped-def]
        model_a = await _runtime_model(app, "m-legit")
        model_b = await _runtime_model(app, "m-other")
        await _verified_dataset(app)
        run_id = await _verified_lumibench_run(app, model_a, scope="verified-only")

        record = await _promote(
            app, model_id=model_b, eval_run_id=run_id, stage="research"
        )
        assert record.decision == "rejected"
        assert any("belongs to model" in r for r in record.reasons)

        factory = app.state.session_factory
        async with factory() as session:
            for model_id, expected in ((model_a, "registered"), (model_b, "registered")):
                model = await session.get(ModelRecordModel, model_id)
                assert model.status == expected, (
                    f"{model_id} status must be untouched: found {model.status}"
                )

    async def test_research_rejection_of_clean_model_records_decision(self, app) -> None:  # type: ignore[no-untyped-def]
        """A binding-valid but failing run IS a legitimate decision about the
        model and may record research-rejected."""
        model_id = await _runtime_model(app, "m-quality")
        await _verified_dataset(app)
        run_id = await _verified_lumibench_run(
            app, "m-quality", scope="verified-only", passed=False
        )

        record = await _promote(app, model_id=model_id, eval_run_id=run_id, stage="research")
        assert record.decision == "rejected"
        assert any("did not pass" in r for r in record.reasons)

        factory = app.state.session_factory
        async with factory() as session:
            model = await session.get(ModelRecordModel, model_id)
            assert model.status == "research-rejected"


class TestTypedMetricsGates:
    def test_nested_lumibench_metrics_never_cast(self) -> None:
        run = EvalRunModel(
            eval_run_id="e",
            provider="p",
            benchmark="lumibench-gh",
            benchmark_version="0",
            metrics={  # type: ignore[arg-type]
                "overall": {"cases": 20.0, "passed": 18.0, "accuracy": 0.9},
                "synthetic": {},
                "verified": {},
                "per_domain": {},
            },
        )
        view = gate_metrics_for_run(run)
        # Typed schema: bookkeeping counters are filtered out.
        assert view == {"accuracy": 0.9}

        ok, reasons, _detail = evaluate_gates(view, {"accuracy": 0.90})
        assert ok, reasons

    def test_production_gates_use_verified_subset_only(self) -> None:
        run = EvalRunModel(
            eval_run_id="e",
            provider="p",
            benchmark="lumibench-gh",
            benchmark_version="0",
            metrics={  # type: ignore[arg-type]
                "overall": {"cases": 20.0, "passed": 20.0, "accuracy": 1.0},
                "synthetic": {"cases": 5.0, "passed": 5.0, "accuracy": 1.0},
                "verified": {},
                "per_domain": {},
            },
        )
        view = gate_metrics_for_run(run, subset="verified")
        # Empty verified subset -> accuracy counts as 0.0 (fail closed) with
        # a gate-threshold reason, never an exception and never a
        # float(dict) cast.
        assert view == {}
        ok, reasons, _detail = evaluate_gates(view, {"accuracy": 0.95})
        assert not ok
        assert any("gate accuracy" in r for r in reasons)

    def test_flat_benchmark_metrics_pass_through(self) -> None:
        run = EvalRunModel(
            eval_run_id="e",
            provider="p",
            benchmark="ghana-synthetic-v1",
            benchmark_version="1.0.0",
            metrics={  # type: ignore[arg-type]
                "grounded_accuracy": 1.0,
                "citation_accuracy": 1.0,
                "abstention_accuracy": 1.0,
                "determinism": 1.0,
            },
        )
        view = gate_metrics_for_run(run)
        assert view["grounded_accuracy"] == 1.0


class TestDatasetEligibility:
    async def test_non_synthetic_registration_requires_source(self, app) -> None:  # type: ignore[no-untyped-def]
        factory = app.state.session_factory
        async with factory() as session:
            try:
                await register_dataset(
                    session,
                    dataset_id="ds-flag-only",
                    name="Caller-labelled verified",
                    version="v1",
                    description="",
                    license_reference="x",
                    permitted_uses=["retrieval"],
                    items=ITEMS,
                    provenance={},
                    actor="t",
                    synthetic=False,
                )
                raise AssertionError("caller-flag verified dataset must be refused")
            except ValueError as exc:
                assert "non-synthetic" in str(exc).lower() or "verified" in str(exc).lower()
            await session.rollback()

    async def test_non_synthetic_registration_refuses_synthetic_source(self, app) -> None:  # type: ignore[no-untyped-def]
        factory = app.state.session_factory
        async with factory() as session:
            session.add(
                SourceModel(
                    source_id="synth-src",
                    title="Synthetic source",
                    publisher="Fixtures",
                    url="https://fixtures.invalid/s",
                    license_reference="synthetic-dev",
                    approved_uses=["retrieval"],
                    synthetic=True,
                    status="approved",
                    reviewer="r",
                )
            )
            await session.commit()
        async with factory() as session:
            try:
                await register_dataset(
                    session,
                    dataset_id="ds-synth-verified",
                    name="Synthetic-linked verified",
                    version="v1",
                    description="",
                    license_reference="x",
                    permitted_uses=["retrieval"],
                    items=ITEMS,
                    provenance={"source_id": "synth-src"},
                    actor="t",
                    synthetic=False,
                )
                raise AssertionError("synthetic source can never verify a dataset")
            except ValueError as exc:
                assert "synthetic" in str(exc)
            await session.rollback()

    async def test_non_synthetic_registration_allows_approved_real_source(self, app) -> None:  # type: ignore[no-untyped-def]
        factory = app.state.session_factory
        async with factory() as session:
            session.add(
                SourceModel(
                    source_id="real-src",
                    title="Real approved source",
                    publisher="Real Publisher",
                    url="https://real.invalid/s",
                    license_reference="cc-by-4.0",
                    approved_uses=["retrieval"],
                    synthetic=False,
                    status="approved",
                    reviewer="r",
                )
            )
            await session.commit()
        async with factory() as session:
            dataset = await register_dataset(
                session,
                dataset_id="ds-real-verified",
                name="Verified from approved source",
                version="v1",
                description="",
                license_reference="cc-by-4.0",
                permitted_uses=["retrieval"],
                items=["Verified item one."],
                provenance={"source_id": "real-src"},
                actor="t",
                synthetic=False,
            )
            await session.commit()
        assert dataset.synthetic is False
        assert dataset.source_id == "real-src"

    async def test_dataset_versions_are_immutable(self, app) -> None:  # type: ignore[no-untyped-def]
        factory = app.state.session_factory
        async with factory() as session:
            await register_dataset(
                session,
                dataset_id="ds-immutable",
                name="Immutable versioning",
                version="v1",
                description="",
                license_reference="synthetic fixture - development only",
                permitted_uses=["retrieval"],
                items=ITEMS,
                provenance={},
                actor="t",
            )
            await session.commit()
        async with factory() as session:
            try:
                await register_dataset(
                    session,
                    dataset_id="ds-immutable",
                    name="Immutable versioning v2",
                    version="v2",
                    description="",
                    license_reference="synthetic fixture - development only",
                    permitted_uses=["retrieval"],
                    items=[*ITEMS, "changed"],
                    provenance={},
                    actor="t",
                )
                raise AssertionError("re-registration at a new version must be refused")
            except ValueError as exc:
                assert "immutable" in str(exc)
            await session.rollback()

    async def test_deprecated_dataset_refuses_new_experiments(self, app) -> None:  # type: ignore[no-untyped-def]
        model_id = await _runtime_model(app, "m-exp-life")
        factory = app.state.session_factory
        async with factory() as session:
            await register_dataset(
                session,
                dataset_id="ds-exp-life",
                name="Lifecycle dataset",
                version="v1",
                description="",
                license_reference="synthetic fixture - development only",
                permitted_uses=["retrieval"],
                items=ITEMS,
                provenance={},
                actor="t",
            )
            await session.commit()
        async with factory() as session:
            dataset = await session.get(DatasetModel, "ds-exp-life")
            dataset.status = "deprecated"
            session.add(dataset)
            await session.commit()
        async with factory() as session:
            try:
                await record_experiment(
                    session,
                    name="experiment on deprecated dataset",
                    dataset_id="ds-exp-life",
                    dataset_version="v1",
                    model_id=model_id,
                    config={},
                    seed=1,
                )
                raise AssertionError("experiment on deprecated dataset must be refused")
            except ValueError as exc:
                assert "not live" in str(exc)
            await session.rollback()


class TestDecisionPersistence:
    async def test_both_decisions_persisted_with_platform_reason(self, app) -> None:  # type: ignore[no-untyped-def]
        model_id = await _runtime_model(app, "m-persist-dec")
        await _verified_dataset(app)
        run_id = await _verified_lumibench_run(app, "m-persist-dec", scope="synthetic-only")

        record = await _promote(
            app, model_id=model_id, eval_run_id=run_id, stage="production", flag=False
        )
        assert record.decision == "rejected"

        factory = app.state.session_factory
        async with factory() as session:
            rows = (
                await session.execute(
                    select(PromotionDecisionModel).where(
                        PromotionDecisionModel.eval_run_id == run_id
                    )
                )
            ).scalars().all()
            assert rows
            assert rows[-1].decision == "rejected"
            assert rows[-1].reasons
