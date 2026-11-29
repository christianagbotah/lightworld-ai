"""Model registry, experiment manifests, promotion gates and lifecycle auditing.

P1-A research integrity invariants (fail-closed):

  * Evaluation results are bound to the exact model identifier, immutable
    model artifact hash, model version, dataset id/version/hash, benchmark
    version and execution configuration (see research.evaluation).
  * A model can NEVER use another model's evaluation results for promotion:
    the eval run's model binding must match the model being promoted, and the
    artifact hash must match the registry record at promotion time.
  * Experiments require the dataset to exist at the exact version and permit
    the intended use.
  * Research-stage approval and production promotion are separate decisions.
  * Synthetic benchmark results alone can NEVER qualify a model for
    production deployment: production promotion requires evidence from a
    non-synthetic (verified) dataset.
  * Both accepted and rejected promotion decisions are persisted.
  * Model and dataset lifecycle transitions are audited.
"""
from __future__ import annotations

import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from lightworld_ai.models import (
    AuditEventModel,
    DatasetModel,
    EvalRunModel,
    ExperimentModel,
    ModelRecordModel,
    PromotionDecisionModel,
)

DEFAULT_GATES: dict[str, float] = {
    "grounded_accuracy": 0.90,
    "citation_accuracy": 0.80,
    "abstention_accuracy": 0.90,
    "determinism": 1.00,
}

PRODUCTION_GATES: dict[str, float] = {
    "grounded_accuracy": 0.95,
    "citation_accuracy": 0.90,
    "abstention_accuracy": 0.95,
    "determinism": 1.00,
}

_VALID_WEIGHTS_SOURCES = {
    "provider-external",
    "open-weights-upstream",
    "lightworld-adapter",
    "lightworld-trained",
}

_LIFECYCLE_TRANSITIONS = {
    "registered": {"promoted", "retired"},
    "promoted": {"retired"},
    "rejected": {"retired"},
    "retired": {"registered"},
}


async def register_model(
    session: AsyncSession,
    *,
    model_id: str,
    name: str,
    family: str,
    weights_source: str,
    license_reference: str,
    base_model: str | None = None,
    version: str = "v1",
    artifact_sha256: str = "",
    parameters: dict[str, object] | None = None,
    notes: str = "",
    actor: str,
) -> ModelRecordModel:
    """Register a model record with its immutable binding fields.

    weights_source distinguishes provider models, upstream open weights,
    adapters and Lightworld-trained weights. ``lightworld-trained`` requires
    trained artifacts AND evaluation evidence; registering it by hand is not
    allowed (no model has been trained).
    """
    if weights_source not in _VALID_WEIGHTS_SOURCES:
        raise ValueError(f"unknown weights_source: {weights_source}")
    if weights_source == "lightworld-trained":
        raise ValueError(
            "lightworld-trained status requires trained artifacts and evaluation "
            "evidence; registering it by hand is not allowed (no model has been "
            "trained)"
        )
    if artifact_sha256 and len(artifact_sha256) != 64:
        raise ValueError("artifact_sha256 must be a 64-character sha256 hex digest")
    existing = await session.get(ModelRecordModel, model_id)
    if existing is not None:
        raise ValueError(f"model already registered: {model_id}")

    model = ModelRecordModel(
        model_id=model_id,
        name=name,
        family=family,
        weights_source=weights_source,
        base_model=base_model,
        license_reference=license_reference,
        version=version,
        artifact_sha256=artifact_sha256,
        parameters=parameters or {},
        status="registered",
        notes=notes,
    )
    session.add(model)
    session.add(
        AuditEventModel(
            actor=actor,
            action="model.registered",
            detail={
                "model_id": model_id,
                "weights_source": weights_source,
                "version": version,
                "artifact_sha256": artifact_sha256 or "<none>",
            },
        )
    )
    await session.flush()
    return model


async def record_experiment(
    session: AsyncSession,
    *,
    name: str,
    dataset_id: str,
    dataset_version: str,
    model_id: str,
    config: dict[str, object],
    seed: int,
    notes: str = "",
    use: str = "training",
) -> ExperimentModel:
    """Record a reproducible experiment manifest (P2 hook).

    P1-A fail-closed validation before recording:
      * the model must exist in the registry;
      * the dataset must exist at EXACTLY this version;
      * the dataset must permit the declared use (training by default).

    The manifest pins dataset id + version + model + config + seed so any
    future training/evaluation run can be reproduced; nothing is executed.
    """
    model = await session.get(ModelRecordModel, model_id)
    if model is None:
        raise LookupError(f"unknown model: {model_id}")
    dataset = await session.get(DatasetModel, dataset_id)
    if dataset is None:
        raise LookupError(f"unknown dataset: {dataset_id}")
    if dataset.version != dataset_version:
        raise ValueError(
            f"dataset version mismatch: {dataset_id} is at {dataset.version}, "
            f"experiment declared {dataset_version}"
        )
    if use not in (dataset.permitted_uses or []):
        raise ValueError(
            f"dataset {dataset_id} does not permit use '{use}' "
            f"(permitted: {sorted(dataset.permitted_uses or [])})"
        )
    experiment = ExperimentModel(
        experiment_id=f"exp-{uuid.uuid4()}",
        name=name,
        dataset_id=dataset_id,
        dataset_version=dataset_version,
        model_id=model_id,
        config={**config, "declared_use": use},
        seed=seed,
        status="recorded",
        notes=notes,
    )
    session.add(experiment)
    await session.flush()
    return experiment


def evaluate_gates(
    metrics: dict[str, float], gates: dict[str, float] | None = None
) -> tuple[bool, list[str], dict[str, object]]:
    """Evaluate promotion gates against recorded metrics. Fail-closed."""
    thresholds = gates or DEFAULT_GATES
    reasons: list[str] = []
    gate_detail: dict[str, object] = {}
    for key, threshold in thresholds.items():
        value = float(metrics.get(key, 0.0))
        passed = value >= threshold
        gate_detail[key] = {"value": value, "threshold": threshold, "passed": passed}
        if not passed:
            reasons.append(f"gate {key}: {value:.4f} < {threshold:.4f}")
    for key in metrics:
        if key not in thresholds:
            reasons.append(f"unrecognized metric in run: {key}")
    return (not reasons), reasons, gate_detail


async def request_promotion(
    session: AsyncSession,
    *,
    model_id: str,
    eval_run_id: str,
    reviewer: str,
    actor: str,
    stage: str = "research",
    gates: dict[str, float] | None = None,
) -> PromotionDecisionModel:
    """Apply promotion gates to a persisted, bound evaluation run.

    Fail-closed research-integrity checks:
      * the evaluation run must belong to EXACTLY this model (a model can
        never use another model's results);
      * the run's model artifact hash must match the current registry record
        (a stale or mismatched artifact cannot be promoted);
      * the run must have passed all benchmark cases;
      * production promotion additionally requires the run to be bound to a
        NON-SYNTHETIC dataset: synthetic benchmark results alone can never
        qualify a model for commercial deployment.

    Both accepted and rejected decisions are persisted with reasons; every
    decision is audit-logged.
    """
    if stage not in {"research", "production"}:
        raise ValueError(f"unknown stage: {stage}")
    model = await session.get(ModelRecordModel, model_id)
    if model is None:
        raise LookupError(f"unknown model: {model_id}")
    run = await session.get(EvalRunModel, eval_run_id)
    if run is None:
        raise LookupError(f"unknown evaluation run: {eval_run_id}")

    reasons: list[str] = []
    if run.model_id != model_id:
        reasons.append(
            f"evaluation run belongs to model '{run.model_id}', not '{model_id}'"
        )
    if run.model_artifact_sha256 != model.artifact_sha256:
        reasons.append(
            "evaluation run artifact hash does not match the model record "
            f"(run: {run.model_artifact_sha256 or '<none>'}, "
            f"record: {model.artifact_sha256 or '<none>'})"
        )
    if not run.passed:
        reasons.append("evaluation run did not pass all benchmark cases")

    thresholds = gates or (PRODUCTION_GATES if stage == "production" else DEFAULT_GATES)
    _gate_ok, gate_reasons, gate_detail = evaluate_gates(dict(run.metrics or {}), thresholds)
    reasons.extend(gate_reasons)

    if stage == "production":
        if not run.dataset_id:
            reasons.append("production promotion requires a dataset-bound evaluation run")
        else:
            dataset = await session.get(DatasetModel, run.dataset_id)
            if dataset is None:
                reasons.append(f"bound dataset not found: {run.dataset_id}")
            elif dataset.synthetic:
                reasons.append(
                    "synthetic benchmark results alone can never qualify a model "
                    "for production deployment (fail-closed)"
                )

    decision = "promoted" if not reasons else "rejected"
    status_map = {"research": ("research-approved", "research-rejected"),
                  "production": ("promoted", "rejected")}
    new_status = status_map[stage][0 if decision == "promoted" else 1]

    record = PromotionDecisionModel(
        model_id=model_id,
        eval_run_id=eval_run_id,
        stage=stage,
        decision=decision,
        gates=gate_detail,
        reasons=reasons,
        decided_by=reviewer,
    )
    session.add(record)
    model.status = new_status
    session.add(model)
    session.add(
        AuditEventModel(
            actor=actor,
            action=f"model.promotion_decision.{stage}",
            detail={
                "model_id": model_id,
                "eval_run_id": eval_run_id,
                "stage": stage,
                "decision": decision,
                "reviewer": reviewer,
                "reasons": reasons,
            },
        )
    )
    await session.flush()
    return record


async def retire_model(
    session: AsyncSession, *, model_id: str, actor: str, reason: str
) -> ModelRecordModel:
    """Lifecycle auditing: retire (or re-activate) a model record."""
    model = await session.get(ModelRecordModel, model_id)
    if model is None:
        raise LookupError(f"unknown model: {model_id}")
    previous_status = model.status
    target = "retired" if previous_status != "retired" else "registered"
    if target not in _LIFECYCLE_TRANSITIONS.get(previous_status, set()):
        raise ValueError(f"cannot transition from status {previous_status}")
    model.status = target
    session.add(model)
    session.add(
        AuditEventModel(
            actor=actor,
            action="model.retired" if target == "retired" else "model.reactivated",
            detail={
                "model_id": model_id,
                "previous_status": previous_status,
                "new_status": target,
                "reason": reason,
            },
        )
    )
    await session.flush()
    return model


async def deprecate_dataset(
    session: AsyncSession, *, dataset_id: str, actor: str, reason: str
) -> DatasetModel:
    """Lifecycle auditing: deprecate (or restore) a dataset record."""
    dataset = await session.get(DatasetModel, dataset_id)
    if dataset is None:
        raise LookupError(f"unknown dataset: {dataset_id}")
    if dataset.status in {"deprecated", "retired"}:
        dataset.status = "registered"
        action = "dataset.restored"
    else:
        dataset.status = "deprecated"
        action = "dataset.deprecated"
    session.add(dataset)
    session.add(
        AuditEventModel(
            actor=actor,
            action=action,
            detail={"dataset_id": dataset_id, "reason": reason},
        )
    )
    await session.flush()
    return dataset
