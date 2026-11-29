"""P1-A research-integrity negative and regression tests.

Covers:
  * binding of evaluation runs to model id / artifact hash / version,
    dataset id / version / hash, benchmark version and execution config;
  * cross-model promotion attempts (a model using another model's results);
  * stale/mismatched artifact hash cannot be promoted;
  * production promotion refused on synthetic-only evidence (fail-closed);
  * research-stage approval separate from production promotion;
  * accepted AND rejected decisions persisted;
  * experiment recording verifies dataset existence, version and permitted use;
  * model/dataset lifecycle auditing;
  * research management restricted to platform admins.
"""
from __future__ import annotations

from sqlalchemy import select
from tests.conftest import register_and_login

from lightworld_ai.knowledge.retrieval import HybridRetriever
from lightworld_ai.models import (
    AuditEventModel,
    DatasetModel,
    EvalRunModel,
    ModelRecordModel,
    PromotionDecisionModel,
)
from lightworld_ai.research.evaluation import run_evaluation

ITEMS = [
    "SYNTHETIC FIXTURE (fictional data for development): sample item one",
    "SYNTHETIC FIXTURE (fictional data for development): sample item two",
]


async def _register_model_and_dataset(app, *, model_id="m-a", artifact=None,
                                      dataset_id="ds-a", synthetic=True):  # type: ignore[no-untyped-def]
    """Register a model + dataset pair.

    By default the model IS the deterministic runtime (runtime_identity +
    the attested implementation hash), so bound evaluations execute. An
    explicit ``artifact`` registers unrelated registered weights instead
    (runtime-identity not declared -> binding must fail closed).
    """
    from lightworld_ai.gateway.deterministic import DeterministicChatProvider

    attestation = DeterministicChatProvider().attestation()
    runtime_model = artifact is None
    model_artifact = attestation.implementation_sha256 if runtime_model else artifact
    parameters = (
        {"runtime_identity": attestation.identity} if runtime_model else {}
    )
    factory = app.state.session_factory
    async with factory() as session:
        model = ModelRecordModel(
            model_id=model_id,
            name=f"Model {model_id}",
            family="open-8b",
            weights_source="lightworld-adapter" if runtime_model else "open-weights-upstream",
            license_reference="apache-2.0",
            version="1.0",
            artifact_sha256=model_artifact,
            parameters=parameters,
        )
        session.add(model)
        dataset = DatasetModel(
            dataset_id=dataset_id,
            name=f"Dataset {dataset_id}",
            version="v1",
            license_reference="synthetic fixture - development only",
            permitted_uses=["retrieval"],
            synthetic=synthetic,
            artifact_sha256="d" * 64,
            item_count=len(ITEMS),
        )
        session.add(dataset)
        await session.commit()
    return model_id, dataset_id


async def _run_bound_eval(app, model_id: str, dataset_id: str, provider) -> str:  # type: ignore[no-untyped-def]
    factory = app.state.session_factory
    from lightworld_ai.knowledge.retrieval import HybridRetriever

    async with factory() as session:
        model = await session.get(ModelRecordModel, model_id)
        dataset = await session.get(DatasetModel, dataset_id)
        run = await run_evaluation(
            session, provider, HybridRetriever(), model=model, dataset=dataset
        )
        await session.commit()
        return str(run.eval_run_id)


async def _promote(app, *, model_id: str, eval_run_id: str, stage: str = "research"):  # type: ignore[no-untyped-def]
    from lightworld_ai.research.registry import request_promotion

    factory = app.state.session_factory
    async with factory() as session:
        record = await request_promotion(
            session,
            model_id=model_id,
            eval_run_id=eval_run_id,
            reviewer="reviewer@example.com",
            actor="actor@example.com",
            stage=stage,
        )
        await session.commit()
        return record


class TestEvalRunBinding:
    async def test_run_binds_every_integrity_field(self, app) -> None:  # type: ignore[no-untyped-def]
        from lightworld_ai.gateway.deterministic import DeterministicChatProvider
        from lightworld_ai.research.evaluation import BENCHMARK_ID, BENCHMARK_VERSION

        attestation = DeterministicChatProvider().attestation()
        model_id, dataset_id = await _register_model_and_dataset(app)
        provider = DeterministicChatProvider()
        run_id = await _run_bound_eval(app, model_id, dataset_id, provider)

        factory = app.state.session_factory
        async with factory() as session:
            run = await session.get(EvalRunModel, run_id)
            assert run.model_id == model_id
            assert run.model_version == "1.0"
            assert run.model_artifact_sha256 == attestation.implementation_sha256
            assert run.dataset_id == dataset_id
            assert run.dataset_version == "v1"
            assert run.dataset_sha256 == "d" * 64
            assert run.benchmark == BENCHMARK_ID
            assert run.benchmark_version == BENCHMARK_VERSION
            config = run.execution_config
            # DIRECTIVE 004-A: the run records the ATTESTED runtime identity,
            # implementation hash, tokenizer, benchmark scope and content hash.
            assert config["runtime_identity"] == attestation.identity
            assert config["runtime_implementation_sha256"] == attestation.implementation_sha256
            assert config["runtime_kind"] == attestation.kind
            assert config["tokenizer"] == attestation.tokenizer
            assert config["benchmark_scope"] == "synthetic-only"
            assert len(config["benchmark_content_sha256"]) == 64
            assert isinstance(run.passed, bool)
            assert run.passed is True

    async def test_unrelated_weights_cannot_be_attributed_results(self, app) -> None:  # type: ignore[no-untyped-def]
        """DIRECTIVE 004-A core case: a deterministic provider run must NOT
        be recordable against a model registered with unrelated weights."""
        import pytest

        from lightworld_ai.gateway.deterministic import DeterministicChatProvider
        from lightworld_ai.research.binding import BindingError

        # m-weights declares no runtime identity and an unrelated artifact hash
        model_id, dataset_id = await _register_model_and_dataset(
            app, model_id="m-weights", artifact="9" * 64
        )
        provider = DeterministicChatProvider()
        factory = app.state.session_factory
        async with factory() as session:
            model = await session.get(ModelRecordModel, model_id)
            dataset = await session.get(DatasetModel, dataset_id)
            with pytest.raises(BindingError) as exc_info:
                await run_evaluation(
                    session, provider, HybridRetriever(), model=model, dataset=dataset
                )
            assert exc_info.value.code in {
                "runtime_identity_undeclared",
                "runtime_artifact_mismatch",
            }

    async def test_declared_identity_with_wrong_hash_fails_closed(self, app) -> None:  # type: ignore[no-untyped-def]
        """A model declaring the runtime identity but a wrong artifact hash
        (classic cross-attribution) is refused."""
        import pytest

        from lightworld_ai.gateway.deterministic import DeterministicChatProvider
        from lightworld_ai.research.binding import BindingError, verify_runtime_binding

        attestation = DeterministicChatProvider().attestation()
        model = ModelRecordModel(
            model_id="m-spoof",
            name="Spoof",
            family="inhouse",
            weights_source="lightworld-adapter",
            license_reference="internal",
            version="1.0",
            artifact_sha256="7" * 64,
            parameters={"runtime_identity": attestation.identity},
        )
        with pytest.raises(BindingError) as exc_info:
            verify_runtime_binding(model, attestation)
        assert exc_info.value.code == "runtime_artifact_mismatch"

    async def test_retired_model_refused(self, app) -> None:  # type: ignore[no-untyped-def]
        import pytest

        from lightworld_ai.gateway.deterministic import DeterministicChatProvider
        from lightworld_ai.research.binding import BindingError

        model_id, dataset_id = await _register_model_and_dataset(app, model_id="m-old")
        factory = app.state.session_factory
        async with factory() as session:
            model = await session.get(ModelRecordModel, model_id)
            model.status = "retired"
            session.add(model)
            await session.commit()
        provider = DeterministicChatProvider()
        async with factory() as session:
            model = await session.get(ModelRecordModel, model_id)
            dataset = await session.get(DatasetModel, dataset_id)
            with pytest.raises(BindingError) as exc_info:
                await run_evaluation(
                    session, provider, HybridRetriever(), model=model, dataset=dataset
                )
            assert exc_info.value.code == "model_retired"

    async def test_deprecated_dataset_refused(self, app) -> None:  # type: ignore[no-untyped-def]
        import pytest

        from lightworld_ai.gateway.deterministic import DeterministicChatProvider
        from lightworld_ai.research.binding import BindingError

        model_id, dataset_id = await _register_model_and_dataset(app, model_id="m-live")
        factory = app.state.session_factory
        async with factory() as session:
            dataset = await session.get(DatasetModel, dataset_id)
            dataset.status = "deprecated"
            session.add(dataset)
            await session.commit()
        provider = DeterministicChatProvider()
        async with factory() as session:
            model = await session.get(ModelRecordModel, model_id)
            dataset = await session.get(DatasetModel, dataset_id)
            with pytest.raises(BindingError) as exc_info:
                await run_evaluation(
                    session, provider, HybridRetriever(), model=model, dataset=dataset
                )
            assert exc_info.value.code == "dataset_not_live"

    async def test_synthetic_only_benchmark_refused_on_non_synthetic_dataset(
        self, app
    ) -> None:  # type: ignore[no-untyped-def]
        """DIRECTIVE 004-B closure: a synthetic-only benchmark cannot be bound
        to a caller-labelled non-synthetic dataset."""
        import pytest

        from lightworld_ai.gateway.deterministic import DeterministicChatProvider
        from lightworld_ai.research.binding import BindingError

        # The dataset is directly inserted with synthetic=False (caller
        # label) - the synthetic benchmark must refuse to bind to it.
        model_id, _ = await _register_model_and_dataset(app, model_id="m-scope")
        factory = app.state.session_factory
        async with factory() as session:
            session.add(
                DatasetModel(
                    dataset_id="ds-verified-label",
                    name="Caller-labelled verified",
                    version="v1",
                    license_reference="unknown",
                    permitted_uses=["retrieval"],
                    synthetic=False,
                    artifact_sha256="5" * 64,
                    item_count=1,
                )
            )
            await session.commit()
        provider = DeterministicChatProvider()
        async with factory() as session:
            model = await session.get(ModelRecordModel, model_id)
            dataset = await session.get(DatasetModel, "ds-verified-label")
            with pytest.raises(BindingError) as exc_info:
                await run_evaluation(
                    session, provider, HybridRetriever(), model=model, dataset=dataset
                )
            assert exc_info.value.code == "scope_dataset_mismatch"


class TestCrossModelPromotionBlocked:
    async def test_model_cannot_use_another_models_results(self, app) -> None:  # type: ignore[no-untyped-def]
        from lightworld_ai.gateway.deterministic import DeterministicChatProvider

        model_a, dataset_id = await _register_model_and_dataset(app, model_id="m-a")
        model_b, _ = await _register_model_and_dataset(app, model_id="m-b", artifact="b" * 64,
                                                        dataset_id="ds-b")
        provider = DeterministicChatProvider()
        run_a = await _run_bound_eval(app, model_a, dataset_id, provider)

        record = await _promote(app, model_id=model_b, eval_run_id=run_a)
        assert record.decision == "rejected"
        assert any("belongs to model" in r for r in record.reasons)
        # and the hash mismatch reason as well (m-b has a different artifact)
        assert any("artifact hash" in r for r in record.reasons)

    async def test_stale_artifact_hash_cannot_be_promoted(self, app) -> None:  # type: ignore[no-untyped-def]
        from lightworld_ai.gateway.deterministic import DeterministicChatProvider

        model_id, dataset_id = await _register_model_and_dataset(app, model_id="m-stale")
        provider = DeterministicChatProvider()
        run_id = await _run_bound_eval(app, model_id, dataset_id, provider)

        # The registry record's artifact hash changes after the run was made.
        factory = app.state.session_factory
        async with factory() as session:
            model = await session.get(ModelRecordModel, model_id)
            model.artifact_sha256 = "e" * 64
            session.add(model)
            await session.commit()

        record = await _promote(app, model_id=model_id, eval_run_id=run_id)
        assert record.decision == "rejected"
        assert any("artifact hash" in r for r in record.reasons)


class TestProductionPromotion:
    async def test_synthetic_only_results_never_qualify_for_production(self, app) -> None:  # type: ignore[no-untyped-def]
        from lightworld_ai.gateway.deterministic import DeterministicChatProvider

        model_id, dataset_id = await _register_model_and_dataset(app, model_id="m-prod")
        provider = DeterministicChatProvider()
        run_id = await _run_bound_eval(app, model_id, dataset_id, provider)

        record = await _promote(app, model_id=model_id, eval_run_id=run_id, stage="production")
        assert record.decision == "rejected"
        assert any("synthetic" in r for r in record.reasons)

    async def test_production_promotion_with_verified_dataset(self, app) -> None:  # type: ignore[no-untyped-def]
        """DIRECTIVE 004-B closure: a synthetic-only benchmark run can never
        be bound to a caller-labelled non-synthetic dataset, so the old
        'verified dataset label unlocks production' path is closed at the
        evaluation-binding level already."""
        import pytest

        from lightworld_ai.gateway.deterministic import DeterministicChatProvider
        from lightworld_ai.research.binding import BindingError

        model_id, _ = await _register_model_and_dataset(app, model_id="m-prod-ok")
        factory = app.state.session_factory
        async with factory() as session:
            session.add(
                DatasetModel(
                    dataset_id="ds-verified",
                    name="Verified dataset",
                    version="v1",
                    license_reference="unknown",
                    permitted_uses=["retrieval"],
                    synthetic=False,
                    artifact_sha256="5" * 64,
                    item_count=1,
                )
            )
            await session.commit()
        provider = DeterministicChatProvider()
        async with factory() as session:
            model = await session.get(ModelRecordModel, model_id)
            dataset = await session.get(DatasetModel, "ds-verified")
            with pytest.raises(BindingError) as exc_info:
                await run_evaluation(
                    session, provider, HybridRetriever(), model=model, dataset=dataset
                )
            assert exc_info.value.code == "scope_dataset_mismatch"

    async def test_research_stage_is_separate_from_production(self, app) -> None:  # type: ignore[no-untyped-def]
        from lightworld_ai.gateway.deterministic import DeterministicChatProvider

        model_id, dataset_id = await _register_model_and_dataset(app, model_id="m-research")
        provider = DeterministicChatProvider()
        run_id = await _run_bound_eval(app, model_id, dataset_id, provider)

        research_decision = await _promote(
            app, model_id=model_id, eval_run_id=run_id, stage="research"
        )
        assert research_decision.decision == "promoted"
        assert research_decision.stage == "research"

        factory = app.state.session_factory
        async with factory() as session:
            model = await session.get(ModelRecordModel, model_id)
            assert model.status == "research-approved"

    async def test_unbound_run_cannot_be_promoted(self, app) -> None:  # type: ignore[no-untyped-def]
        """A legacy unbound run (no model binding, pre-DIRECTIVE-004 shape)
        can never promote any model. Bound evaluation is now mandatory, so
        the legacy row is inserted directly to keep this regression."""
        import uuid as uuid_mod

        model_id, _ = await _register_model_and_dataset(app, model_id="m-unbound")
        factory = app.state.session_factory
        async with factory() as session:
            session.add(
                EvalRunModel(
                    eval_run_id=f"eval-{uuid_mod.uuid4()}",
                    provider="legacy",
                    benchmark="legacy",
                    benchmark_version="0",
                    model_id="",
                    model_version="",
                    model_artifact_sha256="",
                    dataset_id="",
                    dataset_version="",
                    dataset_sha256="",
                    execution_config={},
                    metrics={},
                    cases_total=1,
                    cases_passed=1,
                    passed=True,
                    case_results=[],
                )
            )
            await session.commit()

        async with factory() as session:
            run = (
                await session.execute(
                    select(EvalRunModel).where(EvalRunModel.provider == "legacy")
                )
            ).scalars().first()
            run_id = str(run.eval_run_id)

        record = await _promote(app, model_id=model_id, eval_run_id=run_id)
        assert record.decision == "rejected"
        assert any("belongs to model" in r for r in record.reasons)

    async def test_unknown_model_promotion_raises(self, app) -> None:  # type: ignore[no-untyped-def]
        import pytest

        with pytest.raises(LookupError):
            await _promote(app, model_id="ghost-model", eval_run_id="eval-ghost")


class TestDecisionPersistence:
    async def test_accepted_and_rejected_decisions_persisted(self, app) -> None:  # type: ignore[no-untyped-def]
        from lightworld_ai.gateway.deterministic import DeterministicChatProvider

        model_ok, ds = await _register_model_and_dataset(app, model_id="m-ok")
        model_bad, _ = await _register_model_and_dataset(
            app, model_id="m-bad", dataset_id="ds-bad"
        )
        provider = DeterministicChatProvider()

        run_ok = await _run_bound_eval(app, model_ok, ds, provider)
        run_bad = await _run_bound_eval(app, model_bad, "ds-bad", provider)

        await _promote(app, model_id=model_ok, eval_run_id=run_ok)
        # m-bad's run is bound to it, but its dataset IS synthetic: production
        # stage must reject it while research stage accepted m-ok.
        rejected_prod = await _promote(
            app, model_id=model_bad, eval_run_id=run_bad, stage="production"
        )

        factory = app.state.session_factory
        async with factory() as session:
            rows = (
                await session.execute(select(PromotionDecisionModel))
            ).scalars().all()
            decisions = {r.eval_run_id: r for r in rows}
            assert decisions[run_ok].decision == "promoted"
            assert decisions[run_ok].stage == "research"
            assert rejected_prod.decision == "rejected"
            assert rejected_prod.reasons
            # audit trail for both the accepted and the rejected decision
            audits = (
                await session.execute(
                    select(AuditEventModel).where(
                        AuditEventModel.action.like("model.promotion_decision%")
                    )
                )
            ).scalars().all()
            assert len(audits) == 2


class TestExperimentValidation:
    async def test_unknown_dataset_rejected(self, app) -> None:  # type: ignore[no-untyped-def]
        from lightworld_ai.research.registry import record_experiment, register_model

        factory = app.state.session_factory
        async with factory() as session:
            await register_model(
                session,
                model_id="m-exp",
                name="Exp model",
                family="open-8b",
                weights_source="open-weights-upstream",
                license_reference="apache-2.0",
                actor="t",
            )
            await session.commit()
        async with factory() as session:
            import pytest

            with pytest.raises(LookupError):
                await record_experiment(
                    session,
                    name="bad",
                    dataset_id="ds-missing",
                    dataset_version="v1",
                    model_id="m-exp",
                    config={},
                    seed=1,
                )

    async def test_dataset_version_mismatch_rejected(self, app) -> None:  # type: ignore[no-untyped-def]
        from lightworld_ai.research.registry import record_experiment

        _model_id, dataset_id = await _register_model_and_dataset(app, model_id="m-exp2")
        factory = app.state.session_factory
        async with factory() as session:
            import pytest

            with pytest.raises(ValueError, match="version mismatch"):
                await record_experiment(
                    session,
                    name="bad-version",
                    dataset_id=dataset_id,
                    dataset_version="v2",
                    model_id="m-exp2",
                    config={},
                    seed=1,
                )

    async def test_non_permitted_use_rejected(self, app) -> None:  # type: ignore[no-untyped-def]
        from lightworld_ai.research.registry import record_experiment

        _model_id, dataset_id = await _register_model_and_dataset(app, model_id="m-exp3")
        factory = app.state.session_factory
        async with factory() as session:
            import pytest

            with pytest.raises(ValueError, match="does not permit use"):
                await record_experiment(
                    session,
                    name="training-on-retrieval-set",
                    dataset_id=dataset_id,
                    dataset_version="v1",
                    model_id="m-exp3",
                    config={},
                    seed=1,
                    use="training",
                )


class TestLifecycleAuditing:
    async def test_model_retire_and_reactivate_audited(self, app) -> None:  # type: ignore[no-untyped-def]
        from lightworld_ai.research.registry import register_model, retire_model

        factory = app.state.session_factory
        async with factory() as session:
            await register_model(
                session,
                model_id="m-life",
                name="Lifecycle model",
                family="open-8b",
                weights_source="open-weights-upstream",
                license_reference="apache-2.0",
                actor="t",
            )
            await session.commit()
        async with factory() as session:
            model = await retire_model(session, model_id="m-life", actor="t", reason="superseded")
            await session.commit()
            assert model.status == "retired"
        async with factory() as session:
            model = await retire_model(session, model_id="m-life", actor="t", reason="restore")
            await session.commit()
            assert model.status == "registered"
            audits = (
                await session.execute(
                    select(AuditEventModel).where(
                        AuditEventModel.action.in_(("model.retired", "model.reactivated"))
                    )
                )
            ).scalars().all()
            assert len(audits) == 2

    async def test_dataset_deprecate_audited(self, app) -> None:  # type: ignore[no-untyped-def]
        from lightworld_ai.research.registry import deprecate_dataset

        _, dataset_id = await _register_model_and_dataset(app, model_id="m-ds-life")
        factory = app.state.session_factory
        async with factory() as session:
            dataset = await deprecate_dataset(
                session, dataset_id=dataset_id, actor="t", reason="stale version"
            )
            await session.commit()
            assert dataset.status == "deprecated"
        async with factory() as session:
            audits = (
                await session.execute(
                    select(AuditEventModel).where(AuditEventModel.action == "dataset.deprecated")
                )
            ).scalars().all()
            assert len(audits) == 1


class TestResearchRequiresPlatformAdmin:
    async def test_tenant_owner_blocked_from_research_management(self, client) -> None:  # type: ignore[no-untyped-def]
        headers = await register_and_login(client, "research-denied@example.com")
        for path in (
            "/api/v1/admin/research/datasets",
            "/api/v1/admin/research/models",
            "/api/v1/admin/research/evaluations",
        ):
            resp = await client.get(path, headers=headers)
            assert resp.status_code == 403, (path, resp.status_code)
        for path in (
            "/api/v1/admin/research/evaluations/run",
            "/api/v1/admin/research/promotions",
        ):
            resp = await client.post(path, json={}, headers=headers)
            assert resp.status_code == 403, (path, resp.status_code)

    async def test_anonymous_blocked_from_research_management(self, client) -> None:  # type: ignore[no-untyped-def]
        resp = await client.get("/api/v1/admin/research/datasets")
        assert resp.status_code == 401
