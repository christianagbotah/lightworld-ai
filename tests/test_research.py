"""P1-002/P1-005/P2: dataset registry, evaluation harness, model registry,
experiment manifests and promotion gates."""
from __future__ import annotations

from lightworld_ai.gateway.deterministic import DeterministicChatProvider
from lightworld_ai.knowledge.retrieval import HybridRetriever
from lightworld_ai.research.datasets import (
    build_manifest,
    register_dataset,
    verify_integrity,
)
from lightworld_ai.research.evaluation import BENCHMARK_CASES, run_evaluation
from lightworld_ai.research.registry import (
    DEFAULT_GATES,
    evaluate_gates,
    record_experiment,
    register_model,
)

ITEMS = [
    "SYNTHETIC FIXTURE (fictional data for development): sample item one",
    "SYNTHETIC FIXTURE (fictional data for development): sample item two",
    "SYNTHETIC FIXTURE (fictional data for development): sample item three",
]


class TestDatasetRegistry:
    async def test_register_and_verify_integrity(self, app) -> None:  # type: ignore[no-untyped-def]
        factory = app.state.session_factory
        async with factory() as session:
            dataset = await register_dataset(
                session,
                dataset_id="ds-retrieval-001",
                name="Retrieval fixture dataset",
                version="v1",
                description="retrieval-only synthetic dataset",
                license_reference="synthetic fixture - development only, no real license",
                permitted_uses=["retrieval"],
                items=ITEMS,
                provenance={"created_by": "test", "origin": "synthetic"},
                actor="tester",
            )
            await session.commit()

            stored = await session.get(type(dataset), "ds-retrieval-001")
            ok, message = verify_integrity(stored, ITEMS)  # type: ignore[arg-type]
            assert ok, message
            assert stored is not None and stored.item_count == 3
            assert stored.artifact_sha256  # content-addressed manifest hash

    async def test_integrity_fails_on_modified_content(self, app) -> None:  # type: ignore[no-untyped-def]
        factory = app.state.session_factory
        async with factory() as session:
            await register_dataset(
                session,
                dataset_id="ds-tamper-001",
                name="Tamper check",
                version="v1",
                description="",
                license_reference="synthetic fixture - development only, no real license",
                permitted_uses=["retrieval"],
                items=ITEMS,
                provenance={},
                actor="tester",
            )
            await session.commit()
        from lightworld_ai.models import DatasetModel

        async with factory() as session:
            stored = await session.get(DatasetModel, "ds-tamper-001")
            tampered = list(ITEMS)
            tampered[1] = "MODIFIED CONTENT breaks the hash"
            ok, message = verify_integrity(stored, tampered)  # type: ignore[arg-type]
            assert not ok
            assert "hash mismatch" in message

    async def test_training_use_is_fail_closed_against_synthetic_sources(self, app) -> None:  # type: ignore[no-untyped-def]
        """Synthetic fixture sources permit retrieval only: creating a
        training dataset linked to them must be refused."""
        factory = app.state.session_factory
        async with factory() as session:
            try:
                await register_dataset(
                    session,
                    dataset_id="ds-training-bad",
                    name="Illegal training set",
                    version="v1",
                    description="",
                    license_reference="synthetic fixture - development only, no real license",
                    permitted_uses=["training"],
                    items=ITEMS,
                    provenance={"source_id": "synth-gh-econ-001"},
                    actor="tester",
                )
                raise AssertionError("training registration must be refused")
            except ValueError as exc:
                assert "TRAINING" in str(exc)
            await session.rollback()

    async def test_training_use_requires_linked_source(self, app) -> None:  # type: ignore[no-untyped-def]
        factory = app.state.session_factory
        async with factory() as session:
            try:
                await register_dataset(
                    session,
                    dataset_id="ds-training-nosource",
                    name="No source",
                    version="v1",
                    description="",
                    license_reference="x",
                    permitted_uses=["training"],
                    items=ITEMS,
                    provenance={},
                    actor="tester",
                )
                raise AssertionError("must be refused")
            except ValueError as exc:
                assert "linked approved source" in str(exc)

    async def test_manifest_is_content_addressed(self) -> None:
        manifest_a, hash_a = build_manifest(ITEMS)
        _manifest_b, hash_b = build_manifest(list(ITEMS))
        assert hash_a == hash_b  # same content -> same hash
        assert manifest_a[0]["sha256"] != manifest_a[1]["sha256"]
        _, hash_c = build_manifest([*ITEMS, "extra item"])
        assert hash_c != hash_a


class TestEvaluationHarness:
    async def test_deterministic_provider_passes_benchmark(self, app) -> None:  # type: ignore[no-untyped-def]
        factory = app.state.session_factory
        provider = DeterministicChatProvider()
        attestation = provider.attestation()
        retriever = HybridRetriever()
        from lightworld_ai.research.evaluation import BENCHMARK_VERSION

        async with factory() as session:
            from lightworld_ai.models import DatasetModel, ModelRecordModel

            model = ModelRecordModel(
                model_id="m-deterministic",
                name="Deterministic v1",
                family="inhouse",
                weights_source="lightworld-adapter",
                license_reference="internal",
                version="1.0",
                artifact_sha256=attestation.implementation_sha256,
                parameters={"runtime_identity": attestation.identity},
            )
            session.add(model)
            dataset = DatasetModel(
                dataset_id="ds-bench",
                name="Benchmark dataset",
                version="v1",
                license_reference="synthetic",
                permitted_uses=["retrieval"],
                synthetic=True,
                artifact_sha256="b" * 64,
                item_count=1,
            )
            session.add(dataset)
            await session.commit()
        async with factory() as session:
            from lightworld_ai.models import DatasetModel, ModelRecordModel

            model = await session.get(ModelRecordModel, "m-deterministic")
            dataset = await session.get(DatasetModel, "ds-bench")
            run = await run_evaluation(
                session, provider, retriever, model=model, dataset=dataset
            )
            await session.commit()
        assert run.cases_total == len(BENCHMARK_CASES) == 8
        assert run.cases_passed == run.cases_total
        assert run.passed is True
        assert run.metrics["grounded_accuracy"] == 1.0
        assert run.metrics["citation_accuracy"] == 1.0
        assert run.metrics["abstention_accuracy"] == 1.0
        assert run.metrics["determinism"] == 1.0
        assert run.benchmark == "ghana-synthetic-v1"
        assert run.benchmark_version == BENCHMARK_VERSION
        # P1-A binding recorded on the run
        assert run.model_id == "m-deterministic"
        assert run.model_version == "1.0"
        assert run.model_artifact_sha256 == attestation.implementation_sha256
        assert run.dataset_id == "ds-bench"
        assert run.dataset_sha256 == "b" * 64

    async def test_eval_run_persisted(self, app) -> None:  # type: ignore[no-untyped-def]
        """DIRECTIVE 004-A: unbound runs are no longer possible - the run is
        bound to the registered deterministic runtime model + dataset."""

        factory = app.state.session_factory
        from lightworld_ai.models import DatasetModel, EvalRunModel, ModelRecordModel

        provider = DeterministicChatProvider()
        attestation = provider.attestation()
        async with factory() as session:
            session.add(
                ModelRecordModel(
                    model_id="m-persist",
                    name="Deterministic persist",
                    family="inhouse",
                    weights_source="lightworld-adapter",
                    license_reference="internal",
                    version="1.0",
                    artifact_sha256=attestation.implementation_sha256,
                    parameters={"runtime_identity": attestation.identity},
                )
            )
            session.add(
                DatasetModel(
                    dataset_id="ds-persist",
                    name="Persist dataset",
                    version="v1",
                    license_reference="synthetic fixture - development only",
                    permitted_uses=["retrieval"],
                    synthetic=True,
                    artifact_sha256="e" * 64,
                    item_count=1,
                )
            )
            await session.commit()
        async with factory() as session:
            model = await session.get(ModelRecordModel, "m-persist")
            dataset = await session.get(DatasetModel, "ds-persist")
            run = await run_evaluation(
                session, provider, HybridRetriever(), model=model, dataset=dataset
            )
            await session.commit()
        async with factory() as session:
            stored = await session.get(EvalRunModel, run.eval_run_id)
            assert stored is not None
            assert stored.metrics["determinism"] == 1.0
            assert len(stored.case_results) == 8  # type: ignore[arg-type]


class TestModelRegistryAndGates:
    async def test_register_model_rejects_untrained_lightworld_claim(self, app) -> None:  # type: ignore[no-untyped-def]
        factory = app.state.session_factory
        async with factory() as session:
            try:
                await register_model(
                    session,
                    model_id="lumi-bogus",
                    name="Lumi (bogus)",
                    family="lumi",
                    weights_source="lightworld-trained",
                    license_reference="proprietary",
                    actor="tester",
                )
                raise AssertionError("must refuse un-evidenced trained-weights claim")
            except ValueError as exc:
                assert "artifacts" in str(exc)
            await session.rollback()

    async def test_experiment_manifest_recorded(self, app) -> None:  # type: ignore[no-untyped-def]
        factory = app.state.session_factory
        async with factory() as session:
            dataset = await register_dataset(
                session,
                dataset_id="ds-retrieval-001",
                name="Retrieval fixture dataset",
                version="v1",
                description="",
                license_reference="synthetic fixture - development only, no real license",
                permitted_uses=["retrieval"],
                items=ITEMS,
                provenance={"origin": "synthetic"},
                actor="tester",
            )
            model = await register_model(
                session,
                model_id="cand-001",
                name="Candidate adapter",
                family="open-8b",
                weights_source="open-weights-upstream",
                license_reference="apache-2.0",
                actor="tester",
            )
            experiment = await record_experiment(
                session,
                name="Adapter probe",
                dataset_id="ds-retrieval-001",
                dataset_version="v1",
                model_id=model.model_id,
                config={"lora_rank": 16, "epochs": 3},
                seed=42,
                use="retrieval",
            )
            await session.commit()
        assert dataset.dataset_id == "ds-retrieval-001"
        assert experiment.experiment_id.startswith("exp-")
        assert experiment.seed == 42 and experiment.status == "recorded"

    def test_gate_math(self) -> None:
        ok, reasons, detail = evaluate_gates(
            {
                "grounded_accuracy": 1.0,
                "citation_accuracy": 1.0,
                "abstention_accuracy": 1.0,
                "determinism": 1.0,
            }
        )
        assert ok and not reasons
        assert detail["determinism"]["passed"] is True

        ok2, reasons2, _ = evaluate_gates({"grounded_accuracy": 0.5})
        assert not ok2
        assert any("grounded_accuracy" in r for r in reasons2)
        # missing metrics count as zero -> fail closed
        ok3, reasons3, _ = evaluate_gates({})
        assert not ok3
        assert len(reasons3) == len(DEFAULT_GATES)

    async def test_promotion_flow_via_api(self, client, platform_admin_headers) -> None:  # type: ignore[no-untyped-def]
        headers = platform_admin_headers

        # register the benchmark dataset (synthetic, retrieval-only)
        ds_resp = await client.post(
            "/api/v1/admin/research/datasets",
            json={
                "dataset_id": "ds-api-bench",
                "name": "API benchmark dataset",
                "version": "v1",
                "description": "synthetic benchmark items",
                "license_reference": "synthetic fixture - development only, no real license",
                "permitted_uses": ["retrieval"],
                "items": ITEMS,
                "provenance": {"origin": "synthetic"},
                "synthetic": True,
            },
            headers=headers,
        )
        assert ds_resp.status_code == 201, ds_resp.text

        # register the deterministic RUNTIME as the candidate model: the
        # executing provider attests identity+hash, and the record must
        # declare exactly that (DIRECTIVE 004-A) or the run is refused.
        from lightworld_ai.gateway.deterministic import DeterministicChatProvider

        attestation = DeterministicChatProvider().attestation()
        model_resp = await client.post(
            "/api/v1/admin/research/models",
            json={
                "model_id": "cand-api-001",
                "name": "Candidate via API (deterministic runtime)",
                "family": "inhouse",
                "weights_source": "lightworld-adapter",
                "license_reference": "apache-2.0",
                "version": "1.0",
                "artifact_sha256": attestation.implementation_sha256,
                "parameters": {"runtime_identity": attestation.identity},
            },
            headers=headers,
        )
        assert model_resp.status_code == 201, model_resp.text

        # run the evaluation harness through the API with full binding
        eval_resp = await client.post(
            "/api/v1/admin/research/evaluations/run",
            json={"model_id": "cand-api-001", "dataset_id": "ds-api-bench"},
            headers=headers,
        )
        assert eval_resp.status_code == 200, eval_resp.text
        eval_run = eval_resp.json()
        assert eval_run["passed"] is True
        assert eval_run["metrics"]["determinism"] == 1.0
        assert eval_run["model_id"] == "cand-api-001"
        assert eval_run["model_artifact_sha256"] == attestation.implementation_sha256
        assert eval_run["execution_config"]["runtime_identity"] == attestation.identity
        assert eval_run["execution_config"]["benchmark_scope"] == "synthetic-only"
        assert len(eval_run["execution_config"]["benchmark_content_sha256"]) == 64
        assert eval_run["dataset_id"] == "ds-api-bench"
        assert eval_run["dataset_sha256"]
        assert eval_run["benchmark_version"]

        # request research-stage promotion - all gates green -> approved
        promo_resp = await client.post(
            "/api/v1/admin/research/promotions",
            json={
                "model_id": "cand-api-001",
                "eval_run_id": eval_run["eval_run_id"],
                "stage": "research",
            },
            headers=headers,
        )
        assert promo_resp.status_code == 200, promo_resp.text
        body = promo_resp.json()
        assert body["decision"] == "promoted"
        assert body["stage"] == "research"
        assert body["gates"]["determinism"]["passed"] is True
        # reviewer identity derived from the authenticated principal
        assert body["decided_by"] == "platform-admin@example.com"

        # the evaluation listing shows the run with its binding
        listing = await client.get(
            "/api/v1/admin/research/evaluations", headers=headers
        )
        assert listing.status_code == 200
        assert any(r["eval_run_id"] == eval_run["eval_run_id"] for r in listing.json())

    async def test_dataset_api_roundtrip_and_fail_closed(  # type: ignore[no-untyped-def]
        self, client, platform_admin_headers
    ) -> None:
        auth_headers = platform_admin_headers
        reg = await client.post(
            "/api/v1/admin/research/datasets",
            json={
                "dataset_id": "ds-api-001",
                "name": "API dataset",
                "version": "v1",
                "description": "retrieval-only",
                "license_reference": "synthetic fixture - development only, no real license",
                "permitted_uses": ["retrieval"],
                "items": ITEMS,
                "provenance": {"origin": "synthetic"},
            },
            headers=auth_headers,
        )
        assert reg.status_code == 201, reg.text
        assert reg.json()["artifact_sha256"]

        verify = await client.post(
            "/api/v1/admin/research/datasets/ds-api-001/verify",
            json={"items": ITEMS},
            headers=auth_headers,
        )
        assert verify.status_code == 200
        assert verify.json()["integrity"] == "ok"

        tampered = await client.post(
            "/api/v1/admin/research/datasets/ds-api-001/verify",
            json={"items": ITEMS[:2]},
            headers=auth_headers,
        )
        assert tampered.status_code == 200
        assert tampered.json()["integrity"] == "failed"

        # fail-closed: training use linked to a synthetic (retrieval-only) source
        bad = await client.post(
            "/api/v1/admin/research/datasets",
            json={
                "dataset_id": "ds-api-bad",
                "name": "Bad training",
                "version": "v1",
                "license_reference": "unknown license",
                "permitted_uses": ["training"],
                "items": ITEMS,
                "provenance": {"source_id": "synth-gh-econ-001"},
            },
            headers=auth_headers,
        )
        assert bad.status_code == 400
        assert "TRAINING" in bad.json()["detail"]

    async def test_research_endpoints_require_admin_auth(self, client) -> None:  # type: ignore[no-untyped-def]
        resp = await client.get("/api/v1/admin/research/datasets")
        assert resp.status_code == 401
