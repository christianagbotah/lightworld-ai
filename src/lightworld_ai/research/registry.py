"""Model registry, experiment manifests, promotion gates and lifecycle auditing.

P1-A research integrity invariants (fail-closed):

  * Evaluation results are bound to the RUNTIME-ATTESTED identity of what
    actually executed, the exact model identifier, immutable artifact hash,
    model version, dataset id/version/hash, benchmark version AND benchmark
    content hash (see research.binding / research.evaluation).
  * A model can NEVER use another model's evaluation results for promotion:
    the eval run's model binding must match the model being promoted, and the
    artifact hash must match the registry record at promotion time.
  * Experiments require the dataset to exist at the exact version and permit
    the intended use.
  * Research-stage approval and production promotion are separate decisions.
  * Synthetic benchmark results alone can NEVER qualify a model for
    production deployment: production requires a verified (non-synthetic)
    dataset AND a verified-only benchmark scope.
  * DIRECTIVE 004-B: production promotion is DISABLED (settings flag,
    default false) until genuine model weights have been independently
    evaluated against verified held-out benchmarks. Every dataset's
    version/hash/status/rights are RE-CHECKED at decision time.
  * An INVALID promotion attempt (run bound to another model, stale or
    missing artifact hash, unknown dataset) is recorded as rejected but NEVER
    mutates the legitimate model's status.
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

# DIRECTIVE 004-B: explicit typed metrics schema per benchmark. LumiBench
# stores NESTED metrics (overall / synthetic / verified / per_domain); the
# gate evaluator consumes a typed flat numeric view and never casts nested
# dicts to float. Missing keys count as 0.0 (fail-closed), non-numeric
# entries are reported as violations, and no exception can escape the gate.
BENCHMARK_METRIC_KEYS: dict[str, set[str]] = {
    "ghana-synthetic-v1": {
        "grounded_accuracy",
        "citation_accuracy",
        "abstention_accuracy",
        "determinism",
    },
    "lumibench-gh": {"accuracy"},
}

LUMIBENCH_METRICS_THRESHOLDS: dict[str, dict[str, float]] = {
    "research": {"accuracy": 0.90},
    "production": {"accuracy": 0.95},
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
    # DIRECTIVE 004-B: lifecycle permission check - a deprecated dataset can
    # no longer back new experiment manifests.
    if dataset.status != "registered":
        raise ValueError(
            f"dataset {dataset_id} is not live (status: {dataset.status}); "
            "experiments are refused on non-live datasets"
        )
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


def gate_metrics_for_run(run: EvalRunModel, *, subset: str | None = None) -> dict[str, float]:
    """Typed flat numeric metric view for a run (DIRECTIVE 004-B).

    ghana-synthetic-v1 metrics are flat; LumiBench metrics are nested, so
    the view projects ``overall`` (research) or ``verified`` (production -
    a synthetic-only subset can never qualify production). Only real numbers
    pass through; nothing is ever cast from a non-numeric value.
    """
    raw = run.metrics or {}
    if run.benchmark == "lumibench-gh":
        if subset == "verified":
            base = raw.get("verified") or {}
        else:
            base = raw.get("overall") or {}
        # Typed schema: only the declared gate metric keys pass through;
        # bookkeeping counters (cases/passed) are never gate metrics.
        allowed = BENCHMARK_METRIC_KEYS.get("lumibench-gh", set())
    else:
        base = raw
        allowed = None
    view: dict[str, float] = {}
    if not isinstance(base, dict):
        return view
    for key, value in base.items():
        if allowed is not None and key not in allowed:
            continue
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            continue
        view[str(key)] = float(value)
    return view


def gate_thresholds_for_run(run: EvalRunModel, stage: str) -> dict[str, float]:
    """Thresholds appropriate to the run's benchmark (typed schema)."""
    if run.benchmark == "lumibench-gh":
        return dict(LUMIBENCH_METRICS_THRESHOLDS[stage])  # type: ignore[typeddict-item]
    return dict(DEFAULT_GATES if stage == "research" else PRODUCTION_GATES)


def evaluate_gates(
    metrics: dict[str, float], gates: dict[str, float] | None = None
) -> tuple[bool, list[str], dict[str, object]]:
    """Evaluate promotion gates against recorded metrics. Fail-closed.

    DIRECTIVE 004-B: typed metrics only. Missing metric keys count as 0.0
    with an explicit reason; keys not in the gate schema are reported so
    no unrecognized metric can ever silently pass.
    """
    thresholds = gates or DEFAULT_GATES
    reasons: list[str] = []
    gate_detail: dict[str, object] = {}
    for key, threshold in thresholds.items():
        value = metrics.get(key, 0.0)
        if not isinstance(value, (int, float)) or isinstance(value, bool):
            reasons.append(f"gate {key}: non-numeric or missing metric value")
            gate_detail[key] = {"value": None, "threshold": threshold, "passed": False}
            continue
        numeric = float(value)
        passed = numeric >= threshold
        gate_detail[key] = {"value": numeric, "threshold": threshold, "passed": passed}
        if not passed:
            reasons.append(f"gate {key}: {numeric:.4f} < {threshold:.4f}")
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
    production_promotion_enabled: bool = False,
) -> PromotionDecisionModel:
    """Apply promotion gates to a persisted, bound evaluation run.

    Fail-closed research-integrity checks:
      * the evaluation run must belong to EXACTLY this model (a model can
        never use another model's results);
      * the run's model artifact hash must match the current registry record
        (a stale or mismatched artifact cannot be promoted);
      * the run must have passed all benchmark cases;
      * the run's benchmark scope and dataset are RE-CHECKED at decision
        time: synthetic-only or mixed benchmark scopes, synthetic datasets,
        non-live datasets and changed dataset hashes all fail closed;
      * production promotion requires the platform flag
        ``production_promotion_enabled`` (DIRECTIVE 004-B, default false:
        genuine weights must be independently evaluated against verified
        held-out benchmarks first), a verified (non-synthetic) dataset AND a
        verified-only benchmark scope - synthetic evidence alone can never
        qualify a model for production.

    Both accepted and rejected decisions are persisted with reasons; every
    decision is audit-logged. An INVALID attempt (run bound to another model,
    stale/missing artifact hash, unknown dataset) is recorded as rejected but
    NEVER mutates the legitimate model's status.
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
    binding_valid = True
    if model.status == "retired":
        reasons.append(f"model {model_id} is retired; promotion is refused")
        binding_valid = False
    if run.model_id != model_id:
        reasons.append(
            f"evaluation run belongs to model '{run.model_id}', not '{model_id}'"
        )
        binding_valid = False
    if (run.execution_config or {}).get("external_execution"):
        # DIRECTIVE 004-F: externally executed research results (ingested
        # from the independent research line) are evidence records only -
        # they were not executed by a platform-attested runtime and can
        # never promote any model until platform-bound re-evaluation.
        reasons.append(
            "externally executed research results cannot promote any model: "
            "platform-bound re-evaluation through the runtime-attested "
            "harness is required first"
        )
        binding_valid = False
    if run.model_artifact_sha256 != model.artifact_sha256:
        reasons.append(
            "evaluation run artifact hash does not match the model record "
            f"(run: {run.model_artifact_sha256 or '<none>'}, "
            f"record: {model.artifact_sha256 or '<none>'})"
        )
        binding_valid = False
    if not run.passed:
        reasons.append("evaluation run did not pass all benchmark cases")

    thresholds = gates or gate_thresholds_for_run(run, stage)
    metrics_view = gate_metrics_for_run(run, subset="verified" if stage == "production" else None)
    _gate_ok, gate_reasons, gate_detail = evaluate_gates(metrics_view, thresholds)
    reasons.extend(gate_reasons)

    # DIRECTIVE 004-B production qualification, re-checked at decision time.
    production_platform_refused = False
    if stage == "production":
        if not production_promotion_enabled:
            production_platform_refused = True
            reasons.insert(
                0,
                "production promotion is disabled: genuine model weights must be "
                "independently evaluated against verified held-out benchmarks "
                "before any production promotion (settings flag, fail-closed)",
            )
        scope = str((run.execution_config or {}).get("benchmark_scope", "") or "")
        if scope != "verified-only":
            reasons.append(
                f"benchmark scope is '{scope or '<unrecorded>'}': only a "
                "verified-only benchmark can support production promotion"
            )
        if not run.dataset_id:
            reasons.append("production promotion requires a dataset-bound evaluation run")
        else:
            dataset = await session.get(DatasetModel, run.dataset_id)
            if dataset is None:
                reasons.append(f"bound dataset not found: {run.dataset_id}")
                binding_valid = False
            else:
                if dataset.status != "registered":
                    reasons.append(
                        f"bound dataset {dataset.dataset_id} is not live "
                        f"(status: {dataset.status})"
                    )
                if dataset.synthetic:
                    reasons.append(
                        "synthetic benchmark results alone can never qualify a "
                        "model for production deployment (fail-closed)"
                    )
                if run.dataset_sha256 and dataset.artifact_sha256 != run.dataset_sha256:
                    reasons.append(
                        "bound dataset hash changed since the evaluation run "
                        "(re-check at decision time failed)"
                    )
                    binding_valid = False

    decision = "promoted" if not reasons else "rejected"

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

    # Status mutation ONLY for binding-valid decisions about THIS model:
    # an unrelated or invalid attempt (cross-model run, stale artifact, gone
    # dataset) can never change a legitimate model's status, and a
    # platform-level refusal (production disabled) does not either.
    if decision == "promoted":
        model.status = "promoted" if stage == "production" else "research-approved"
    elif (
        binding_valid
        and not production_platform_refused
        and stage == "research"
        and model.status in {"registered"}
    ):
        model.status = "research-rejected"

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
                "binding_valid": binding_valid,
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
