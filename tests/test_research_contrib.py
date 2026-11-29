"""DIRECTIVE 004-F: research-collaboration consolidation regressions.

The independent research line (PR #3 / research/lumi_lab/v1) is consolidated
with the central model registry:

  * the tools are PRESERVED verbatim (standalone, still runnable);
  * verified results flow into the CENTRAL registry through the ingest gate
    (single authority, no duplicate authoritative systems);
  * the smoke artifact's hash chain is verified against the preserved
    script; tampered or foreign artifacts are refused;
  * the ingested result records the NEGATIVE held-out outcome exactly;
  * externally executed runs can never promote any model;
  * the preserved tool tests still pass unchanged.
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from lightworld_ai.models import (
    AuditEventModel,
    ModelRecordModel,
)
from lightworld_ai.research.contrib import (
    LUMI_LAB_MODEL_ID,
    ingest_lumi_lab_result,
    verify_smoke_artifact,
)
from lightworld_ai.research.registry import request_promotion

_REPO_ROOT = Path(__file__).resolve().parents[1]
_ARTIFACT_PATH = _REPO_ROOT / "research" / "lumi_lab" / "v1" / "train_smoke_result.json"


@pytest.fixture
def artifact() -> dict:
    return json.loads(_ARTIFACT_PATH.read_text())


class TestArtifactVerification:
    def test_preserved_artifact_verifies(self, artifact: dict) -> None:
        verify_smoke_artifact(artifact)

    def test_tampered_script_hash_refused(self, artifact: dict) -> None:
        tampered = dict(artifact)
        tampered["script_sha256"] = "f" * 64
        with pytest.raises(ValueError, match="script hash mismatch"):
            verify_smoke_artifact(tampered)

    def test_missing_fields_refused(self, artifact: dict) -> None:
        partial = {k: v for k, v in artifact.items() if k != "state_tensor_sha256"}
        with pytest.raises(ValueError, match="missing required fields"):
            verify_smoke_artifact(partial)

    def test_commercial_claim_refused(self, artifact: dict) -> None:
        dishonest = dict(artifact)
        dishonest["commercial_model"] = True
        with pytest.raises(ValueError, match="commercial_model"):
            verify_smoke_artifact(dishonest)

    def test_malformed_hash_refused(self, artifact: dict) -> None:
        malformed = dict(artifact)
        malformed["corpus_sha256"] = "not-a-hash"
        with pytest.raises(ValueError, match="64-hex"):
            verify_smoke_artifact(malformed)


class TestIngestIntoCentralRegistry:
    async def test_ingestion_creates_bound_records(self, app, artifact: dict) -> None:  # type: ignore[no-untyped-def]
        factory = app.state.session_factory
        async with factory() as session:
            model, dataset, run = await ingest_lumi_lab_result(
                session, artifact, actor="admin@example.com"
            )
            await session.commit()

        assert model.model_id == LUMI_LAB_MODEL_ID
        assert model.weights_source == "lightworld-trained"
        assert model.artifact_sha256 == artifact["state_tensor_sha256"]
        assert model.parameters["runtime_identity"] == "lumi-lab-offline-smoke-v1"
        assert model.parameters["commercial_model"] is False

        assert dataset.dataset_id == "lumi-smoke-corpus-v1"
        assert dataset.synthetic is True
        assert dataset.artifact_sha256 == artifact["corpus_sha256"]

        assert run.provider == "lumi-lab-offline"
        assert run.benchmark == "lumi-smoke-001"
        assert run.model_id == LUMI_LAB_MODEL_ID
        assert run.model_artifact_sha256 == artifact["state_tensor_sha256"]
        assert run.dataset_sha256 == artifact["corpus_sha256"]
        # The NEGATIVE held-out result is recorded exactly as executed.
        assert run.passed is False
        assert run.cases_total == 20
        assert run.cases_passed == 0
        assert run.metrics["heldout_exact_sum_accuracy"] == 0.0
        assert run.metrics["train_exact_sum_accuracy"] == 0.75
        assert run.execution_config["external_execution"] is True
        assert run.execution_config["benchmark_scope"] == "synthetic-only"
        assert run.execution_config["script_sha256"] == artifact["script_sha256"]

        # Single authority: everything lives in the central registry tables.
        async with factory() as session:
            audits = (
                await session.execute(
                    AuditEventModel.__table__.select().where(
                        AuditEventModel.action == "research.external_result_ingested"
                    )
                )
            ).fetchall()
            assert audits, "ingestion must be audited"

    async def test_rebinding_different_state_tensor_refused(self, app, artifact: dict) -> None:  # type: ignore[no-untyped-def]
        factory = app.state.session_factory
        async with factory() as session:
            await ingest_lumi_lab_result(session, artifact, actor="a@example.com")
            await session.commit()
        tampered = dict(artifact)
        tampered["state_tensor_sha256"] = "e" * 64
        async with factory() as session:
            with pytest.raises(ValueError, match="different state tensor"):
                await ingest_lumi_lab_result(session, tampered, actor="a@example.com")
            await session.rollback()

    async def test_ingested_run_can_never_promote(self, app, artifact: dict) -> None:  # type: ignore[no-untyped-def]
        factory = app.state.session_factory
        async with factory() as session:
            _model, _dataset, run = await ingest_lumi_lab_result(
                session, artifact, actor="admin@example.com"
            )
            await session.commit()
        run_id = str(run.eval_run_id)

        async with factory() as session:
            record = await request_promotion(
                session,
                model_id=LUMI_LAB_MODEL_ID,
                eval_run_id=run_id,
                reviewer="reviewer@example.com",
                actor="reviewer@example.com",
                stage="research",
            )
            await session.commit()

        assert record.decision == "rejected"
        assert any("externally executed" in r for r in record.reasons)

        # The legitimate model record is NOT mutated by the refused attempt.
        async with factory() as session:
            stored = await session.get(ModelRecordModel, LUMI_LAB_MODEL_ID)
            assert stored.status == "registered"

    async def test_ingest_route_requires_platform_admin(self, client, artifact: dict) -> None:  # type: ignore[no-untyped-def]
        from tests.conftest import register_and_login

        headers = await register_and_login(client, "contrib-denied@example.com")
        resp = await client.post(
            "/api/v1/admin/research/contrib/lumi-lab-smoke",
            json={"artifact": artifact},
            headers=headers,
        )
        assert resp.status_code == 403

    async def test_ingest_route_happy_path_and_tamper(  # type: ignore[no-untyped-def]
        self, client, platform_admin_headers, artifact: dict
    ) -> None:
        resp = await client.post(
            "/api/v1/admin/research/contrib/lumi-lab-smoke",
            json={"artifact": artifact},
            headers=platform_admin_headers,
        )
        assert resp.status_code == 201, resp.text
        body = resp.json()
        assert body["model_id"] == LUMI_LAB_MODEL_ID
        assert body["passed"] is False
        assert body["external_execution"] is True

        tampered = dict(artifact)
        tampered["script_sha256"] = "0" * 64
        denied = await client.post(
            "/api/v1/admin/research/contrib/lumi-lab-smoke",
            json={"artifact": tampered},
            headers=platform_admin_headers,
        )
        assert denied.status_code == 400
        assert "script hash mismatch" in denied.json()["detail"]


class TestPreservedToolsStillRun:
    def test_lumi_lab_tool_tests_pass_unchanged(self) -> None:
        """The independent offline research tools keep working verbatim."""
        result = subprocess.run(
            [
                sys.executable,
                "-m",
                "pytest",
                "-o",
                "addopts=",
                "-q",
                "research/lumi_lab/v1/test_baseline.py",
                "research/lumi_lab/v1/test_bench.py",
                "research/lumi_lab/v1/test_training_pipeline.py",
            ],
            cwd=_REPO_ROOT,
            capture_output=True,
            text=True,
            timeout=600,
        )
        assert result.returncode == 0, result.stdout[-2000:] + result.stderr[-2000:]
        assert "passed" in result.stdout or "no tests ran" in result.stdout
