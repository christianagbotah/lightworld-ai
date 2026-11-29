"""DIRECTIVE 004-A: evaluation-run binding to the ACTUAL executing runtime.

Fail-closed rules enforced here (used by BOTH evaluation runners):

  * an evaluation binds to the runtime ATTESTED by the provider itself, never
    to a caller-supplied model_id: the model record must DECLARE the
    attested runtime identity and carry the attested implementation hash,
    so a deterministic rule-engine run can never be attributed to
    unrelated registered model weights;
  * retired models, deprecated datasets, absent or malformed (non-64-hex)
    artifact hashes are rejected;
  * experiment manifests must match the model and the dataset (id AND
    version) actually being evaluated;
  * a synthetic-only benchmark cannot be recorded against a non-synthetic
    (verified) dataset - the run scope and the dataset label must agree;
  * the benchmark content hash is recorded on the run so results are bound
    to the exact benchmark items that produced them.

Every rejection is a BindingError with a machine-readable code.
"""
from __future__ import annotations

import hashlib
import json
import re
from typing import Any

from lightworld_ai.gateway.base import RuntimeAttestation
from lightworld_ai.models import DatasetModel, ExperimentModel, ModelRecordModel

_HEX64 = re.compile(r"^[0-9a-f]{64}$")

_SYNTHETIC_ONLY = "synthetic-only"


class BindingError(ValueError):
    """A fail-closed evaluation binding violation (DIRECTIVE 004-A)."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(f"[{code}] {message}")
        self.code = code


def content_hash(payload: object) -> str:
    """Canonical sha256 over a JSON-serializable payload (sorted keys)."""
    canonical = json.dumps(payload, sort_keys=True, ensure_ascii=True)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def benchmark_scope(origins: set[str]) -> str:
    """Classify a benchmark's scope from its item origins.

    "verified-only" | "mixed" | "synthetic-only". A synthetic-only benchmark
    can never support production promotion; a mixed scope can neither.
    """
    if origins and origins <= {"verified"}:
        return "verified-only"
    if origins and "verified" in origins:
        return "mixed"
    return _SYNTHETIC_ONLY


def verify_runtime_binding(model: ModelRecordModel, attestation: RuntimeAttestation) -> None:
    """The model record must BE the attested runtime (or fail closed)."""
    if model.status == "retired":
        raise BindingError(
            "model_retired",
            f"model {model.model_id} is retired; evaluation is refused",
        )
    artifact = model.artifact_sha256 or ""
    if not _HEX64.match(artifact):
        raise BindingError(
            "model_artifact_malformed",
            f"model {model.model_id} has no valid artifact hash "
            f"({artifact or '<empty>'}); evaluation is refused",
        )
    declared_identity = (model.parameters or {}).get("runtime_identity")
    if not declared_identity:
        raise BindingError(
            "runtime_identity_undeclared",
            f"model {model.model_id} does not declare a runtime_identity; "
            "evaluation is refused",
        )
    if declared_identity != attestation.identity:
        raise BindingError(
            "runtime_identity_mismatch",
            f"model {model.model_id} declares runtime '{declared_identity}' but "
            f"the executing runtime attested '{attestation.identity}'",
        )
    if model.artifact_sha256 != attestation.implementation_sha256:
        raise BindingError(
            "runtime_artifact_mismatch",
            f"model {model.model_id} artifact {model.artifact_sha256[:12]}... does "
            f"not match the attested executing implementation "
            f"{attestation.implementation_sha256[:12]}...; results produced by "
            f"{attestation.identity} cannot be attributed to this model",
        )


def verify_dataset_binding(dataset: DatasetModel, *, benchmark_scope_value: str) -> None:
    """The dataset must be live, content-addressed and scope-consistent."""
    if dataset.status != "registered":
        raise BindingError(
            "dataset_not_live",
            f"dataset {dataset.dataset_id} status is {dataset.status}; "
            "evaluation is refused",
        )
    artifact = dataset.artifact_sha256 or ""
    if not _HEX64.match(artifact):
        raise BindingError(
            "dataset_artifact_malformed",
            f"dataset {dataset.dataset_id} has no valid artifact hash "
            f"({artifact or '<empty>'}); evaluation is refused",
        )
    if benchmark_scope_value == _SYNTHETIC_ONLY and dataset.synthetic is False:
        raise BindingError(
            "scope_dataset_mismatch",
            f"a synthetic-only benchmark cannot be bound to non-synthetic "
            f"(verified) dataset {dataset.dataset_id}",
        )


def verify_experiment_binding(
    experiment: ExperimentModel,
    model: ModelRecordModel,
    dataset: DatasetModel,
) -> None:
    """The experiment manifest must reference exactly this model + dataset."""
    if experiment.model_id != model.model_id:
        raise BindingError(
            "experiment_model_mismatch",
            f"experiment {experiment.experiment_id} binds model "
            f"{experiment.model_id}, not {model.model_id}",
        )
    if experiment.dataset_id != dataset.dataset_id:
        raise BindingError(
            "experiment_dataset_mismatch",
            f"experiment {experiment.experiment_id} binds dataset "
            f"{experiment.dataset_id}, not {dataset.dataset_id}",
        )
    if experiment.dataset_version != dataset.version:
        raise BindingError(
            "experiment_version_mismatch",
            f"experiment {experiment.experiment_id} declares dataset version "
            f"{experiment.dataset_version}, dataset is at {dataset.version}",
        )


def canonical_cases(cases: list[Any]) -> list[dict[str, object]]:
    """Canonical, hashable projection of benchmark cases (ghana-synthetic-v1)."""
    return [
        {
            "case_id": case.case_id,
            "question": case.question,
            "expected_source_id": case.expected_source_id,
            "expected_keywords": list(case.expected_keywords),
        }
        for case in cases
    ]


def canonical_items(items: list[Any]) -> list[dict[str, object]]:
    """Canonical, hashable projection of LumiBench items."""
    return [
        {
            "item_id": item.item_id,
            "domain": item.domain,
            "version": item.version,
            "origin": item.origin,
            "question": item.question,
            "difficulty": item.difficulty,
            "expected": {
                "source_id": item.expected.expected_source_id,
                "keywords": list(item.expected.expected_keywords),
                "forbidden_keywords": list(item.expected.forbidden_keywords),
                "value": item.expected.expected_value,
            },
            "provenance": item.provenance,
            "reviewer": item.reviewer,
            "status": item.status,
            "scoring_method": item.scoring.method,
            "pass_threshold": item.scoring.pass_threshold,
        }
        for item in items
    ]
