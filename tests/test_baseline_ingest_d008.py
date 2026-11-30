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
    QWEN17_BASELINE,
    QWEN17_BASELINE_MODEL_ID,
    QWEN_BASELINE,
    QWEN_BASELINE_MODEL_ID,
    SMOLLM_BASELINE,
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
            for name in ("result.json", "environment.txt", "runner.py"):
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
            for name in ("snapshot.json", "environment.txt", "runner.py"):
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
            for name in ("result.json", "environment.txt", "runner.py"):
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


class TestQwen17BaselineEvidence:
    """DIRECTIVE 009: LUMI-BASELINE-003 preserved + ingested.

    ChatGPT's Qwen3-1.7B comparison baseline (PR #14, hosted run
    46344189288, genuine CPU inference on verified pretrained weight
    artifacts) is preserved as evidence and integrated through the same
    fail-closed ingest gate. The result (14/24, 58.33%) is recorded
    EXACTLY; the model is NOT approved for production (best hosted
    comparator to date, still below the qualification bar).
    """

    def test_qwen17_evidence_chain_verifies(self) -> None:
        verified = verify_baseline_evidence(spec=QWEN17_BASELINE)
        result = verified["result"]
        assert verified["spec"].tag == "LUMI-BASELINE-003"
        assert result["score"]["correct"] == 14
        assert result["score"]["total"] == 24
        assert result["score"]["missing"] == 0
        assert result["device"] == "cpu"
        assert "not production qualification" in result["scope"]
        assert result["model"] == "Qwen/Qwen3-1.7B"
        assert result["revision"].startswith("70d244c")

    def test_qwen17_artifact_hash_is_canonical_and_stable(self) -> None:
        verified = verify_baseline_evidence(spec=QWEN17_BASELINE)
        sizes = _qwen17_pinned_sizes()
        assert (
            compute_baseline_artifact_sha256(
                verified["snapshot"], pinned_sizes=sizes
            )
            == verified["artifact_sha256"]
        )

    def test_all_three_baselines_share_one_benchmark_suite(self) -> None:
        b1 = verify_baseline_evidence(spec=SMOLLM_BASELINE)
        b2 = verify_baseline_evidence(spec=QWEN_BASELINE)
        b3 = verify_baseline_evidence(spec=QWEN17_BASELINE)
        assert (
            b1["result"]["benchmark_sha256"]
            == b2["result"]["benchmark_sha256"]
            == b3["result"]["benchmark_sha256"]
        ), "all three hosted runs must bind the same frozen public suite"

    def test_qwen17_runner_chain_binds_preserved_runner(
        self, tmp_path: Path
    ) -> None:
        import shutil

        verified = verify_baseline_evidence(spec=QWEN17_BASELINE)
        for name in ("result.json", "snapshot.json", "environment.txt"):
            shutil.copy(verified["spec"].evidence_dir / name, tmp_path / name)
        with pytest.raises(BaselineEvidenceError, match=r"runner\.py missing"):
            verify_baseline_evidence(evidence_dir=tmp_path)

    def test_qwen17_tampered_runner_refused(self, tmp_path: Path) -> None:
        import shutil

        verified = verify_baseline_evidence(spec=QWEN17_BASELINE)
        for name in ("result.json", "snapshot.json", "environment.txt"):
            shutil.copy(verified["spec"].evidence_dir / name, tmp_path / name)
        (tmp_path / "runner.py").write_text("# tampered runner\n")
        with pytest.raises(BaselineEvidenceError, match="runner hash mismatch"):
            verify_baseline_evidence(evidence_dir=tmp_path)


def _qwen17_pinned_sizes() -> dict[str, int]:
    from lightworld_ai.research.baseline_ingest import _pinned_file_sizes

    return _pinned_file_sizes(QWEN17_BASELINE)


class TestQwen17IngestIntoCentralRegistry:
    async def test_ingestion_creates_bound_records(self, app) -> None:  # type: ignore[no-untyped-def]
        factory = app.state.session_factory
        async with factory() as session:
            model, dataset, run = await ingest_hosted_baseline_result(
                session, actor="research-ops@lightworld.local", spec=QWEN17_BASELINE
            )
            await session.commit()

        assert model.model_id == QWEN17_BASELINE_MODEL_ID
        assert model.family == "Qwen3"
        assert model.weights_source == "open-weights-upstream"
        assert (
            model.artifact_sha256
            == verify_baseline_evidence(spec=QWEN17_BASELINE)["artifact_sha256"]
        )
        assert model.parameters["commercial_model"] is False
        assert model.parameters["upstream_revision"].startswith("70d244c")
        assert "FAILED" in model.parameters["qualification"]
        assert "14/24" in model.parameters["qualification"]

        # All three baselines bind the SAME frozen public dataset record.
        assert dataset.dataset_id == BASELINE_DATASET_ID
        assert dataset.synthetic is True
        assert dataset.item_count == 24

        assert run.provider == "hosted-cpu-runner"
        assert run.model_artifact_sha256 == model.artifact_sha256
        assert (run.execution_config or {}).get("external_execution") is True
        assert run.cases_total == 24
        assert run.cases_passed == 14
        assert run.passed is False  # qualification FAILED, recorded honestly
        assert run.metrics["strict_exact_match"] == round(14 / 24, 4)
        assert len(run.case_results or []) == 24

    async def test_qwen17_run_can_never_promote(self, app) -> None:  # type: ignore[no-untyped-def]
        factory = app.state.session_factory
        async with factory() as session:
            model, _dataset, run = await ingest_hosted_baseline_result(
                session, actor="research-ops@lightworld.local", spec=QWEN17_BASELINE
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
        async with factory() as session:
            record = await session.get(ModelRecordModel, QWEN17_BASELINE_MODEL_ID)
            assert record.status == "registered"

    async def test_all_three_models_registered_and_unqualified(
        self, app
    ) -> None:
        factory = app.state.session_factory
        async with factory() as session:
            await ingest_hosted_baseline_result(session, actor="a@lightworld.local")
            await ingest_hosted_baseline_result(
                session, actor="a@lightworld.local", spec=QWEN_BASELINE
            )
            await ingest_hosted_baseline_result(
                session, actor="a@lightworld.local", spec=QWEN17_BASELINE
            )
            await session.commit()
        async with factory() as session:
            smollm = await session.get(ModelRecordModel, BASELINE_MODEL_ID)
            qwen_small = await session.get(ModelRecordModel, QWEN_BASELINE_MODEL_ID)
            qwen_17 = await session.get(ModelRecordModel, QWEN17_BASELINE_MODEL_ID)
            assert smollm is not None and qwen_small is not None
            assert qwen_17 is not None
            assert "FAILED" in smollm.parameters["qualification"]
            assert "FAILED" in qwen_small.parameters["qualification"]
            assert "FAILED" in qwen_17.parameters["qualification"]
            hashes = {
                smollm.artifact_sha256,
                qwen_small.artifact_sha256,
                qwen_17.artifact_sha256,
            }
            assert len(hashes) == 3

    async def test_qwen17_audit_event_persisted(self, app) -> None:  # type: ignore[no-untyped-def]
        factory = app.state.session_factory
        async with factory() as session:
            await ingest_hosted_baseline_result(
                session, actor="research-ops@lightworld.local", spec=QWEN17_BASELINE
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
        assert events
        detail = events[0].detail
        assert detail["strict_exact_match"] == "14/24"
        assert detail["qualification"] == "FAILED"
        assert detail["evidence_tag"] == "LUMI-BASELINE-003"
        assert detail["source"] == "research/qwen3-1p7b-baseline (PR #14)"


class TestQwenBaselineEvidence:
    """DIRECTIVE 008 addendum D: LUMI-BASELINE-002 preserved + ingested.

    ChatGPT's Qwen3-0.6B comparison baseline (PR #11, hosted run
    46329044465) is preserved as evidence and integrated through the same
    fail-closed ingest gate. The negative qualification result (5/24,
    20.83%) is recorded EXACTLY; the model is NOT approved for production.
    """

    def test_qwen_evidence_chain_verifies(self) -> None:
        verified = verify_baseline_evidence(spec=QWEN_BASELINE)
        result = verified["result"]
        assert verified["spec"].tag == "LUMI-BASELINE-002"
        assert result["score"]["correct"] == 5
        assert result["score"]["total"] == 24
        assert result["device"] == "cpu"
        assert "not production qualification" in result["scope"]
        assert result["model"] == "Qwen/Qwen3-0.6B"
        assert result["revision"].startswith("c1899de")

    def test_qwen_artifact_hash_is_canonical_and_stable(self) -> None:
        verified = verify_baseline_evidence(spec=QWEN_BASELINE)
        sizes = _qwen_pinned_sizes()
        assert (
            compute_baseline_artifact_sha256(
                verified["snapshot"], pinned_sizes=sizes
            )
            == verified["artifact_sha256"]
        )

    def test_both_baselines_share_one_benchmark_suite(self) -> None:
        b1 = verify_baseline_evidence(spec=SMOLLM_BASELINE)
        b2 = verify_baseline_evidence(spec=QWEN_BASELINE)
        assert (
            b1["result"]["benchmark_sha256"]
            == b2["result"]["benchmark_sha256"]
        ), "both hosted runs must bind the same frozen public suite"

    def test_qwen_runner_chain_binds_preserved_runner(self, tmp_path: Path) -> None:
        import shutil

        verified = verify_baseline_evidence(spec=QWEN_BASELINE)
        # Copy the evidence; drop the preserved runner -> the chain must
        # refuse rather than silently trusting a mutable live runner.
        for name in ("result.json", "snapshot.json", "environment.txt"):
            shutil.copy(verified["spec"].evidence_dir / name, tmp_path / name)
        with pytest.raises(BaselineEvidenceError, match=r"runner\.py missing"):
            verify_baseline_evidence(evidence_dir=tmp_path)

    def test_qwen_tampered_runner_refused(self, tmp_path: Path) -> None:
        import shutil

        verified = verify_baseline_evidence(spec=QWEN_BASELINE)
        for name in ("result.json", "snapshot.json", "environment.txt"):
            shutil.copy(verified["spec"].evidence_dir / name, tmp_path / name)
        (tmp_path / "runner.py").write_text("# tampered runner\n")
        with pytest.raises(BaselineEvidenceError, match="runner hash mismatch"):
            verify_baseline_evidence(evidence_dir=tmp_path)


def _qwen_pinned_sizes() -> dict[str, int]:
    from lightworld_ai.research.baseline_ingest import _pinned_file_sizes

    return _pinned_file_sizes(QWEN_BASELINE)


class TestQwenIngestIntoCentralRegistry:
    async def test_ingestion_creates_bound_records(self, app) -> None:  # type: ignore[no-untyped-def]
        factory = app.state.session_factory
        async with factory() as session:
            model, dataset, run = await ingest_hosted_baseline_result(
                session, actor="research-ops@lightworld.local", spec=QWEN_BASELINE
            )
            await session.commit()

        assert model.model_id == QWEN_BASELINE_MODEL_ID
        assert model.family == "Qwen3"
        assert model.weights_source == "open-weights-upstream"
        assert (
            model.artifact_sha256
            == verify_baseline_evidence(spec=QWEN_BASELINE)["artifact_sha256"]
        )
        assert model.parameters["commercial_model"] is False
        assert model.parameters["upstream_revision"].startswith("c1899de")
        assert "FAILED" in model.parameters["qualification"]
        assert "5/24" in model.parameters["qualification"]

        # Both baselines bind the SAME frozen public dataset record.
        assert dataset.dataset_id == BASELINE_DATASET_ID
        assert dataset.synthetic is True
        assert dataset.item_count == 24

        assert run.provider == "hosted-cpu-runner"
        assert run.model_artifact_sha256 == model.artifact_sha256
        assert (run.execution_config or {}).get("external_execution") is True
        assert run.cases_total == 24
        assert run.cases_passed == 5
        assert run.passed is False  # qualification FAILED, recorded honestly
        assert run.metrics["strict_exact_match"] == round(5 / 24, 4)
        assert len(run.case_results or []) == 24

    async def test_qwen_run_can_never_promote(self, app) -> None:  # type: ignore[no-untyped-def]
        factory = app.state.session_factory
        async with factory() as session:
            model, _dataset, run = await ingest_hosted_baseline_result(
                session, actor="research-ops@lightworld.local", spec=QWEN_BASELINE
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
        async with factory() as session:
            record = await session.get(ModelRecordModel, QWEN_BASELINE_MODEL_ID)
            assert record.status == "registered"

    async def test_qwen_and_smollm_both_registered_and_unqualified(
        self, app
    ) -> None:
        factory = app.state.session_factory
        async with factory() as session:
            await ingest_hosted_baseline_result(session, actor="a@lightworld.local")
            await ingest_hosted_baseline_result(
                session, actor="a@lightworld.local", spec=QWEN_BASELINE
            )
            await session.commit()
        async with factory() as session:
            smollm = await session.get(ModelRecordModel, BASELINE_MODEL_ID)
            qwen = await session.get(ModelRecordModel, QWEN_BASELINE_MODEL_ID)
            assert smollm is not None and qwen is not None
            assert "FAILED" in smollm.parameters["qualification"]
            assert "FAILED" in qwen.parameters["qualification"]
            assert smollm.artifact_sha256 != qwen.artifact_sha256

    async def test_qwen_audit_event_persisted(self, app) -> None:  # type: ignore[no-untyped-def]
        factory = app.state.session_factory
        async with factory() as session:
            await ingest_hosted_baseline_result(
                session, actor="research-ops@lightworld.local", spec=QWEN_BASELINE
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
        assert events
        detail = events[0].detail
        assert detail["strict_exact_match"] == "5/24"
        assert detail["qualification"] == "FAILED"
        assert detail["evidence_tag"] == "LUMI-BASELINE-002"
        assert detail["source"] == "research/qwen3-small-baseline (PR #11)"
