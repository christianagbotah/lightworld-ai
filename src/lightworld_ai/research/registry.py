"""Model registry, experiment manifests and promotion gates.

Promotion is fail-closed: a model can only be promoted through a recorded
evaluation run that passes every gate (groundedness, citation accuracy,
abstention, determinism). Every decision is persisted with reasons.
"""
from __future__ import annotations

import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from lightworld_ai.models import (
    AuditEventModel,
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


async def register_model(
    session: AsyncSession,
    *,
    model_id: str,
    name: str,
    family: str,
    weights_source: str,
    license_reference: str,
    base_model: str | None = None,
    parameters: dict[str, object] | None = None,
    notes: str = "",
    actor: str,
) -> ModelRecordModel:
    """Register a model record. weights_source distinguishes provider models,
    upstream open weights, adapters and Lightworld-trained weights."""
    if weights_source not in {
        "provider-external",
        "open-weights-upstream",
        "lightworld-adapter",
        "lightworld-trained",
    }:
        raise ValueError(f"unknown weights_source: {weights_source}")
    if weights_source == "lightworld-trained":
        raise ValueError(
            "lightworld-trained status requires trained artifacts and evaluation "
            "evidence; registering it by hand is not allowed (no model has been "
            "trained)"
        )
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
        parameters=parameters or {},
        status="registered",
        notes=notes,
    )
    session.add(model)
    session.add(
        AuditEventModel(
            actor=actor,
            action="model.registered",
            detail={"model_id": model_id, "weights_source": weights_source},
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
) -> ExperimentModel:
    """Record a reproducible experiment manifest (P2 hook).

    The manifest pins dataset id + version + model + config + seed so any
    future training/evaluation run can be reproduced; nothing is executed.
    """
    model = await session.get(ModelRecordModel, model_id)
    if model is None:
        raise LookupError(f"unknown model: {model_id}")
    experiment = ExperimentModel(
        experiment_id=f"exp-{uuid.uuid4()}",
        name=name,
        dataset_id=dataset_id,
        dataset_version=dataset_version,
        model_id=model_id,
        config=config,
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
    gates: dict[str, float] | None = None,
) -> PromotionDecisionModel:
    """Apply promotion gates to a persisted evaluation run.

    Promotes the model only when every gate passes; otherwise records a
    rejection with machine-readable reasons. Fail-closed: an evaluation run
    with missing metrics counts as 0 and cannot pass.
    """
    model = await session.get(ModelRecordModel, model_id)
    if model is None:
        raise LookupError(f"unknown model: {model_id}")
    run = await session.get(EvalRunModel, eval_run_id)
    if run is None:
        raise LookupError(f"unknown evaluation run: {eval_run_id}")
    if not run.passed:
        raise ValueError("evaluation run did not pass all benchmark cases")

    metrics: dict[str, float] = dict(run.metrics or {})
    gate_ok, reasons, gate_detail = evaluate_gates(metrics, gates)
    decision = "promoted" if gate_ok else "rejected"

    record = PromotionDecisionModel(
        model_id=model_id,
        eval_run_id=eval_run_id,
        decision=decision,
        gates=gate_detail,
        reasons=reasons,
        decided_by=reviewer,
    )
    session.add(record)
    if gate_ok:
        model.status = "promoted"
    else:
        model.status = "rejected"
    session.add(
        AuditEventModel(
            actor=actor,
            action="model.promotion_decision",
            detail={
                "model_id": model_id,
                "eval_run_id": eval_run_id,
                "decision": decision,
                "reasons": reasons,
            },
        )
    )
    await session.flush()
    return record
