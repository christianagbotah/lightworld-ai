"""DIRECTIVE 004-F: research-collaboration contribution ingest.

Consolidates the INDEPENDENT research line (PR #3, branch
``research/lumi-lab-v1``) with the central model registry without discarding
either implementation and without creating a duplicate authoritative system:

  * the independent offline research tools are PRESERVED verbatim under
    ``research/lumi_lab/v1/`` (their own README, tests, rights review and
    executed artifacts) - they remain standalone and runnable;
  * the central model registry (this package) stays the SINGLE authority:
    verified results flow in through this gate as ordinary registry rows;
    there is no second registry;
  * ``ingest_lumi_lab_result`` verifies the artifact's hash chain against
    the preserved script (script_sha256 must equal the sha256 of the
    vendored ``train_smoke.py``), requires the honest flags
    (commercial_model=false) and persists:
      - a ModelRecord row bound to the exact state-tensor hash,
      - a DatasetModel row for the smoke corpus (bound to corpus hash),
      - an EvalRun row marked ``external_execution`` with the full hash
        chain in its execution configuration;
  * externally executed runs can NEVER be promoted: request_promotion
    refuses any run whose execution configuration carries
    ``external_execution`` (they were not executed by a platform-attested
    runtime), so ingested research results are evidence records only until
    platform-bound re-evaluation happens.

The preserved smoke result is a NEGATIVE result (0/20 held-out) and is
recorded exactly as such: no model is production-ready, no model was
promoted, no commercial claim is made.
"""
from __future__ import annotations

import hashlib
import re
import uuid
from pathlib import Path
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from lightworld_ai.models import (
    AuditEventModel,
    DatasetModel,
    EvalRunModel,
    ModelRecordModel,
)

_HEX64 = re.compile(r"^[0-9a-f]{64}$")

LUMI_LAB_MODEL_ID = "lumi-smoke-tiny-causal-v1"
LUMI_LAB_DATASET_ID = "lumi-smoke-corpus-v1"
LUMI_LAB_BENCHMARK = "lumi-smoke-001"
LUMI_LAB_RUNTIME_IDENTITY = "lumi-lab-offline-smoke-v1"

_REPO_ROOT = Path(__file__).resolve().parents[3]
_SMOKE_SCRIPT = _REPO_ROOT / "research" / "lumi_lab" / "v1" / "train_smoke.py"

_REQUIRED_FIELDS = (
    "scope",
    "seed",
    "script_sha256",
    "state_tensor_sha256",
    "corpus_sha256",
    "parameters",
    "train_examples",
    "heldout_examples",
    "final_train",
    "final_heldout",
    "commercial_model",
)


def _sha256_file(path: Path) -> str | None:
    if not path.is_file():
        return None
    return hashlib.sha256(path.read_bytes()).hexdigest()


def verify_smoke_artifact(artifact: Any) -> None:
    """Verify a Lumi Lab smoke-result artifact fail-closed.

    Checks the recorded hash chain against the preserved script, the hash
    formats, the field presence and the honesty flags. Raises ValueError
    with a machine-readable reason on any tampering or gap.
    """
    if not isinstance(artifact, dict):
        raise ValueError("artifact must be a JSON object")
    missing = [f for f in _REQUIRED_FIELDS if f not in artifact]
    if missing:
        raise ValueError(f"artifact missing required fields: {missing}")
    for field in ("script_sha256", "state_tensor_sha256", "corpus_sha256"):
        value = str(artifact[field])
        if not _HEX64.match(value):
            raise ValueError(f"artifact field {field} is not a 64-hex sha256: {value!r}")

    script_hash = _sha256_file(_SMOKE_SCRIPT)
    if script_hash is None:
        raise ValueError(
            "the preserved smoke script research/lumi_lab/v1/train_smoke.py is "
            "not present; the hash chain cannot be verified"
        )
    if str(artifact["script_sha256"]) != script_hash:
        raise ValueError(
            "script hash mismatch: the artifact does not correspond to the "
            "preserved train_smoke.py (tampered or foreign artifact refused)"
        )

    if artifact.get("commercial_model") is not False:
        raise ValueError(
            "a smoke experiment can never declare commercial_model != false "
            "(fail-closed honesty flag)"
        )
    heldout = artifact.get("final_heldout") or {}
    train = artifact.get("final_train") or {}
    if not isinstance(heldout, dict) or "examples" not in heldout:
        raise ValueError("final_heldout must record example counts")
    if not isinstance(train, dict) or "examples" not in train:
        raise ValueError("final_train must record example counts")


async def ingest_lumi_lab_result(
    session: AsyncSession,
    artifact: dict[str, Any],
    *,
    actor: str,
    model_id: str = LUMI_LAB_MODEL_ID,
) -> tuple[ModelRecordModel, DatasetModel, EvalRunModel]:
    """Ingest a verified Lumi Lab smoke result into the CENTRAL registry.

    Returns (model, dataset, run). The run is marked ``external_execution``:
    an evidence record only - never promotable (request_promotion refuses
    externally executed runs), and the smoke result itself is a negative
    held-out result recorded exactly as it executed.
    """
    verify_smoke_artifact(artifact)

    state_tensor_sha256 = str(artifact["state_tensor_sha256"])
    corpus_sha256 = str(artifact["corpus_sha256"])

    # Model record: the ONLY path that may create a lightworld-trained row,
    # because the artifact's hash chain was verified against the preserved
    # script. Re-ingestion must bind the SAME state tensor.
    model = await session.get(ModelRecordModel, model_id)
    if model is None:
        model = ModelRecordModel(
            model_id=model_id,
            name="Lumi Lab smoke transformer (18k params, tiny causal)",
            family="lumi-smoke",
            weights_source="lightworld-trained",
            base_model=None,
            license_reference="internal - research smoke, negative held-out result",
            version="v1",
            artifact_sha256=state_tensor_sha256,
            parameters={
                "runtime_identity": LUMI_LAB_RUNTIME_IDENTITY,
                "parameters_count": artifact["parameters"],
                "seed": artifact["seed"],
                "torch_version": artifact.get("torch_version", ""),
                "device": artifact.get("device", ""),
                "checkpoint_saved": artifact.get("checkpoint_saved", False),
                "commercial_model": False,
                "ingested_from": "research/lumi_lab/v1 (PR #3 independent line)",
            },
            status="registered",
            notes=(
                "Externally executed CPU smoke experiment ingested from the "
                "independent research branch; held-out exact-sum 0/20 "
                "(negative result); checkpoint not retained."
            ),
        )
        session.add(model)
    else:
        if model.artifact_sha256 != state_tensor_sha256:
            raise ValueError(
                f"model {model_id} already registered with a different state "
                "tensor hash; artifacts cannot be re-bound to other weights"
            )

    # Dataset row for the smoke corpus (single central registry, no
    # second authority).
    dataset = await session.get(DatasetModel, LUMI_LAB_DATASET_ID)
    if dataset is None:
        train_examples = int(artifact.get("train_examples", 0))
        heldout_examples = int(artifact.get("heldout_examples", 0))
        dataset = DatasetModel(
            dataset_id=LUMI_LAB_DATASET_ID,
            name="Lumi Lab smoke corpus (synthetic causal mechanics)",
            version="v1",
            description=(
                "Synthetic corpus generated by the independent Lumi Lab "
                "smoke experiment; recorded via the contribution gate."
            ),
            license_reference="internal - synthetic research corpus",
            permitted_uses=["retrieval"],
            status="registered",
            synthetic=True,
            source_id=None,
            provenance={
                "origin": "lumi-lab-v1 synthetic generator",
                "corpus_sha256": corpus_sha256,
            },
            content_manifest=[],
            artifact_sha256=corpus_sha256,
            item_count=train_examples + heldout_examples,
        )
        session.add(dataset)
    elif dataset.artifact_sha256 != corpus_sha256:
        raise ValueError(
            "smoke corpus already registered with a different corpus hash"
        )

    heldout = artifact.get("final_heldout") or {}
    train = artifact.get("final_train") or {}
    heldout_examples = int(heldout.get("examples", 0))
    heldout_correct = int(heldout.get("exact_sum_count", 0))
    train_examples = int(train.get("examples", 0))
    train_correct = int(train.get("exact_sum_count", 0))

    run = EvalRunModel(
        eval_run_id=f"eval-{uuid.uuid4()}",
        experiment_id=None,
        provider="lumi-lab-offline",
        benchmark=LUMI_LAB_BENCHMARK,
        benchmark_version="1",
        model_id=model_id,
        model_version=model.version,
        model_artifact_sha256=state_tensor_sha256,
        dataset_id=LUMI_LAB_DATASET_ID,
        dataset_version=dataset.version,
        dataset_sha256=corpus_sha256,
        execution_config={
            "benchmark_scope": "synthetic-only",
            "external_execution": True,
            "external_environment": "isolated CPU runtime (independent research branch)",
            "runtime_identity": LUMI_LAB_RUNTIME_IDENTITY,
            "script_sha256": str(artifact["script_sha256"]),
            "state_tensor_sha256": state_tensor_sha256,
            "corpus_sha256": corpus_sha256,
            "seed": artifact["seed"],
            "steps": artifact.get("steps"),
            "torch_version": artifact.get("torch_version", ""),
            "device": artifact.get("device", ""),
            "scope": artifact.get("scope", ""),
            "commercial_model": False,
            "checkpoint_saved": artifact.get("checkpoint_saved", False),
            "ingested_by": actor,
        },
        metrics={
            "heldout_exact_sum_accuracy": round(heldout_correct / max(heldout_examples, 1), 4),
            "train_exact_sum_accuracy": round(train_correct / max(train_examples, 1), 4),
            "heldout_perplexity": float(heldout.get("perplexity", 0.0)),
        },
        cases_total=heldout_examples,
        cases_passed=heldout_correct,
        passed=False,  # negative held-out result, recorded honestly
        case_results=[
            {
                "stage": "heldout",
                "examples": heldout_examples,
                "exact_sum_count": heldout_correct,
            },
            {
                "stage": "train",
                "examples": train_examples,
                "exact_sum_count": train_correct,
            },
        ],
    )
    session.add(run)

    session.add(
        AuditEventModel(
            actor=actor,
            action="research.external_result_ingested",
            detail={
                "model_id": model_id,
                "eval_run_id": run.eval_run_id,
                "benchmark": LUMI_LAB_BENCHMARK,
                "script_sha256": str(artifact["script_sha256"]),
                "state_tensor_sha256": state_tensor_sha256,
                "corpus_sha256": corpus_sha256,
                "heldout_exact_sum": f"{heldout_correct}/{heldout_examples}",
                "commercial_model": False,
                "source": "research/lumi_lab/v1 (PR #3)",
            },
        )
    )
    await session.flush()
    return model, dataset, run
