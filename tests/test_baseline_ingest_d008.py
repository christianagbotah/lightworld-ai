"""DIRECTIVE 008 Task 1: hosted-baseline evidence ingest regressions.

ChatGPT's first genuine pretrained model evaluation (PR #9,
research/hosted-smollm-baseline, hosted CPU run 46319036595) is integrated
into the CENTRAL model registry through the fail-closed ingest gate:

  * the in-repo evidence chain verifies (canonical snapshot hash, benchmark
    hash, runner hash, per-domain score arithmetic, prediction counts);
  * tampered evidence (snapshot hash, benchmark hash, runner hash, score
    arithmetic, license, scope honesty) is REFUSED;
  * the model record binds the exact upstream snapshot artifact hash
    derived from the pinned digests/sizes with the SAME canonical
    algorithm as on-disk weight verification;
  * the executed result is recorded EXACTLY (2/24 - qualification
    FAILED); the run is external_execution and can NEVER promote;
  * re-ingestion of the same evidence binds the same artifact (no
    re-binding to other weights).
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from sqlalchemy import select

from lightworld_ai.models import (
    AuditEventModel,
    ModelRecordModel,
)
from lightworld_ai.research.baseline_ingest import (
    BASELINE_DATASET_ID,
    BASELINE_MODEL_ID,
    BaselineEvidenceError,
    compute_baseline_artifact_sha256,
    ingest_hosted_baseline_result,
    verify_baseline_evidence,
)
from lightworld_ai.research.registry import request_promotion

_REPO_ROOT = Path(__file__).resolve().parents[1]
_EVIDENCE = _REPO_ROOT / "docs" / "research" / "evidence" / "LUMI-BASELINE-001"


@pytest.fixture
def verified() -> dict:
    return verify_baseline_evidence()


class TestEvidenceChainVerification:
    def test_preserved_evidence_verifies(self, verified: dict) -> None:
        result = verified["result"]
        assert result["score"]["correct"] == 2
        assert result["score"]["total"] == 24
        assert result["device"] == "cpu"
        assert "not production qualification" in result["scope"]

    def test_artifact_hash_is_canonical_and_stable(self, verified: dict) -> None:
        snapshot = verified["snapshot"]
        assert compute_baseline_artifact_sha256(snapshot) == verified["artifact_sha256"]
        assert len(verified["artifact_sha256"]) == 64

    def test_tampered_snapshot_content_refused(self, verified: dict) -> None:
        snapshot = json.loads(json.dumps(verified["snapshot"]))
        snapshot["files"]["model.safetensors"] = "f" * 64
        # Re-serialize to a temp evidence dir with the tampered snapshot.
        import shutil
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            tampered_dir = Path(tmp)
            for name in ("result.json", "environment.txt"):
                shutil.copy(_EVIDENCE / name, tampered_dir / name)
            (tampered_dir / "snapshot.json").write_text(json.dumps(snapshot))
            with pytest.raises(BaselineEvidenceError, match="snapshot manifest"):
                verify_baseline_evidence(evidence_dir=tampered_dir)

    def test_missing_evidence_file_refused(self) -> None:
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            with pytest.raises(BaselineEvidenceError, match="missing"):
                verify_baseline_evidence(evidence_dir=Path(tmp))

    def test_score_arithmetic_refused_when_tampered(
        self, verified: dict
    ) -> None:
        import shutil
        import tempfile

        result = json.loads(json.dumps(verified["result"]))
        result["score"]["correct"] = 24  # dishonest inflation
        with tempfile.TemporaryDirectory() as tmp:
            tampered_dir = Path(tmp)
            for name in ("snapshot.json", "environment.txt"):
                shutil.copy(_EVIDENCE / name, tampered_dir / name)
            (tampered_dir / "result.json").write_text(json.dumps(result))
            with pytest.raises(BaselineEvidenceError, match="per-domain"):
                verify_baseline_evidence(evidence_dir=tampered_dir)

    def test_license_refused_when_not_apache(self, verified: dict) -> None:
        import shutil
        import tempfile

        snapshot = json.loads(json.dumps(verified["snapshot"]))
        snapshot["license"] = "proprietary"
        canonical = json.dumps(
            snapshot, sort_keys=True, separators=(",", ":")
        )
        with tempfile.TemporaryDirectory() as tmp:
            tampered_dir = Path(tmp)
            for name in ("result.json", "environment.txt"):
                shutil.copy(_EVIDENCE / name, tampered_dir / name)
            (tampered_dir / "snapshot.json").write_text(json.dumps(snapshot))
            # Re-pin the recorded manifest hash to the tampered canonical
            # form to prove the license gate itself (not the hash gate)
            # refuses a non-Apache snapshot.
            import hashlib

            result = json.loads(json.dumps(verified["result"]))
            result["snapshot_manifest_sha256"] = hashlib.sha256(
                canonical.encode()
            ).hexdigest()
            (tampered_dir / "result.json").write_text(json.dumps(result))
            with pytest.raises(BaselineEvidenceError, match=r"Apache-2\.0"):
                verify_baseline_evidence(evidence_dir=tampered_dir)


class TestIngestIntoCentralRegistry:
    async def test_ingestion_creates_bound_records(self, app) -> None:  # type: ignore[no-untyped-def]
        factory = app.state.session_factory
        async with factory() as session:
            model, dataset, run = await ingest_hosted_baseline_result(
                session, actor="research-ops@lightworld.local"
            )
            await session.commit()

        assert model.model_id == BASELINE_MODEL_ID
        assert model.weights_source == "open-weights-upstream"
        assert model.artifact_sha256 == verify_baseline_evidence()["artifact_sha256"]
        assert model.status == "registered"
        assert model.parameters["commercial_model"] is False
        assert model.parameters["upstream_revision"].startswith("12fd25f")
        assert "FAILED" in model.parameters["qualification"]

        assert dataset.dataset_id == BASELINE_DATASET_ID
        assert dataset.synthetic is True
        assert dataset.item_count == 24

        assert run.provider == "hosted-cpu-runner"
        assert run.model_artifact_sha256 == model.artifact_sha256
        assert (run.execution_config or {}).get("external_execution") is True
        assert (run.execution_config or {}).get("benchmark_scope") == "synthetic-only"
        assert run.cases_total == 24
        assert run.cases_passed == 2
        assert run.passed is False  # qualification FAILED, recorded honestly
        assert run.metrics["strict_exact_match"] == round(2 / 24, 4)
        assert len(run.case_results or []) == 24

    async def test_ingested_run_can_never_promote(self, app) -> None:  # type: ignore[no-untyped-def]
        factory = app.state.session_factory
        async with factory() as session:
            model, _dataset, run = await ingest_hosted_baseline_result(
                session, actor="research-ops@lightworld.local"
            )
            await session.commit()

        async with factory() as session:
            decision = await request_promotion(
                session,
                model_id=model.model_id,
                eval_run_id=run.eval_run_id,
                reviewer="reviewer@lightworld.local",
                actor="reviewer@lightworld.local",
                stage="research",
            )
            await session.commit()

        assert decision.decision == "rejected"
        assert any(
            "externally executed research results cannot promote" in reason
            for reason in decision.reasons
        )
        # The negative-result model's status is untouched by the refusal.
        async with factory() as session:
            record = await session.get(ModelRecordModel, BASELINE_MODEL_ID)
            assert record.status == "registered"

    async def test_audit_event_persisted(self, app) -> None:  # type: ignore[no-untyped-def]
        factory = app.state.session_factory
        async with factory() as session:
            await ingest_hosted_baseline_result(
                session, actor="research-ops@lightworld.local"
            )
            await session.commit()

        async with factory() as session:
            events = (
                (
                    await session.execute(
                        select(AuditEventModel).where(
                            AuditEventModel.action == "research.hosted_baseline_ingested"
                        )
                    )
                )
                .scalars()
                .all()
            )
        assert events, "no audit event for the baseline ingest"
        detail = events[0].detail
        assert detail["strict_exact_match"] == "2/24"
        assert detail["qualification"] == "FAILED"
        assert detail["commercial_model"] is False

    async def test_reingestion_binds_same_artifact(self, app) -> None:  # type: ignore[no-untyped-def]
        factory = app.state.session_factory
        async with factory() as session:
            await ingest_hosted_baseline_result(
                session, actor="a@lightworld.local"
            )
            await session.commit()
        async with factory() as session:
            model, _dataset, second_run = await ingest_hosted_baseline_result(
                session, actor="a@lightworld.local"
            )
            await session.commit()
        # Same model bound, a second evidence run recorded.
        assert model.artifact_sha256 == verify_baseline_evidence()["artifact_sha256"]
        assert second_run.eval_run_id
        assert second_run.passed is False

    async def test_rebinding_different_snapshot_refused(self, app) -> None:  # type: ignore[no-untyped-def]
        factory = app.state.session_factory
        async with factory() as session:
            await ingest_hosted_baseline_result(
                session, actor="a@lightworld.local"
            )
            await session.commit()
        # Simulate a foreign snapshot bound to the same model id.
        async with factory() as session:
            record = await session.get(ModelRecordModel, BASELINE_MODEL_ID)
            record.artifact_sha256 = "e" * 64
            await session.commit()
        async with factory() as session:
            with pytest.raises(BaselineEvidenceError, match="different artifact"):
                await ingest_hosted_baseline_result(
                    session, actor="a@lightworld.local"
                )
            await session.rollback()
