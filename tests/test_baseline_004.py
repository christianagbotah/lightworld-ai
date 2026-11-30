"""Preserved BF16 CPU experiment, never a commercial qualification."""
import shutil
from pathlib import Path

import pytest

from lightworld_ai.research.baseline_ingest import (
    ALL_BASELINES,
    QWEN4_BASELINE,
    BaselineEvidenceError,
    ingest_hosted_baseline_result,
    verify_baseline_evidence,
)


def test_b004_hash_chain() -> None:
    evidence = verify_baseline_evidence(spec=QWEN4_BASELINE)
    result = evidence["result"]
    assert result["score"]["correct"] == 21
    assert result["score"]["total"] == 24
    assert result["dtype"] == "bfloat16"
    assert result["model"] == "Qwen/Qwen3-4B"
    hashes = {
        verify_baseline_evidence(spec=s)["result"]["benchmark_sha256"]
        for s in ALL_BASELINES
    }
    assert len(hashes) == 1


def test_b004_modified_result_refused(tmp_path: Path) -> None:
    shutil.copytree(QWEN4_BASELINE.evidence_dir, tmp_path / "copy")
    root = tmp_path / "copy"
    with (root / "result.json").open("a") as stream:
        stream.write(" ")
    with pytest.raises(BaselineEvidenceError, match="result digest mismatch"):
        verify_baseline_evidence(spec=QWEN4_BASELINE, evidence_dir=root)


async def test_b004_external_ingest_not_qualified(app) -> None:  # type: ignore[no-untyped-def]
    async with app.state.session_factory() as session:
        model, dataset, run = await ingest_hosted_baseline_result(
            session, actor="research-review@example.com", spec=QWEN4_BASELINE
        )
        assert model.model_id == "qwen3-4b"
        assert dataset.synthetic
        assert run.cases_passed == 21
        assert run.cases_total == 24
        assert not run.passed
        assert run.execution_config["external_execution"] is True
        assert run.execution_config["dtype"] == "bfloat16"
