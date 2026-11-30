"""Platform-admin research endpoints (P1-A/P1-B/P1-C surface).

Global research management: datasets, model registry, bound evaluation runs,
experiment manifests, promotion gates and lifecycle auditing. All routes
require a platform administrator (P0-A); reviewer/actor identities are always
derived from the authenticated principal.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from lightworld_ai.api.deps import (
    AuthContext,
    get_db,
    require_platform_admin,
)
from lightworld_ai.gateway.base import ChatProvider
from lightworld_ai.knowledge.retrieval import HybridRetriever
from lightworld_ai.models import DatasetModel, EvalRunModel, ModelRecordModel
from lightworld_ai.research.binding import BindingError
from lightworld_ai.research.datasets import as_public, register_dataset, verify_integrity
from lightworld_ai.research.evaluation import run_evaluation
from lightworld_ai.research.registry import (
    deprecate_dataset,
    record_experiment,
    register_model,
    request_promotion,
    retire_model,
)

router = APIRouter(prefix="/admin/research", tags=["research"])


class DatasetRegisterRequest(BaseModel):
    dataset_id: str = Field(min_length=3, max_length=64, pattern=r"^[a-z0-9-]+$")
    name: str = Field(min_length=3, max_length=255)
    version: str = Field(min_length=1, max_length=64)
    description: str = Field(default="", max_length=2000)
    license_reference: str = Field(min_length=3, max_length=255)
    permitted_uses: list[str] = Field(min_length=1)
    items: list[str] = Field(min_length=1)
    provenance: dict[str, str] = Field(default_factory=dict)
    synthetic: bool = True


class DatasetVerifyRequest(BaseModel):
    items: list[str] = Field(min_length=1)


class LifecycleRequest(BaseModel):
    reason: str = Field(min_length=3, max_length=2000)


class ModelRegisterRequest(BaseModel):
    model_id: str = Field(min_length=3, max_length=64, pattern=r"^[a-z0-9-]+$")
    name: str = Field(min_length=3, max_length=255)
    family: str = Field(min_length=1, max_length=255)
    weights_source: str = Field(
        pattern=r"^(provider-external|open-weights-upstream|lightworld-adapter)$"
    )
    license_reference: str = Field(min_length=3, max_length=255)
    base_model: str | None = Field(default=None, max_length=255)
    version: str = Field(default="v1", min_length=1, max_length=64)
    artifact_sha256: str = Field(default="", max_length=64, pattern=r"^[a-f0-9]*$")
    parameters: dict[str, str] = Field(default_factory=dict)
    notes: str = Field(default="", max_length=2000)


class ExperimentRequest(BaseModel):
    name: str = Field(min_length=3, max_length=255)
    dataset_id: str = Field(min_length=3, max_length=64)
    dataset_version: str = Field(min_length=1, max_length=64)
    model_id: str = Field(min_length=3, max_length=64)
    config: dict[str, str] = Field(default_factory=dict)
    seed: int = Field(default=0, ge=0)
    use: str = Field(default="training", pattern=r"^(training|retrieval|redistribution)$")
    notes: str = Field(default="", max_length=2000)


class EvalRunRequest(BaseModel):
    """Bound evaluation run request (P1-A).

    model_id and dataset_id are REQUIRED: every run is bound to the exact
    model identifier + artifact hash + version and the dataset id + version +
    artifact hash, plus the benchmark version and execution configuration.
    """

    model_id: str = Field(min_length=3, max_length=64)
    dataset_id: str = Field(min_length=3, max_length=64)
    experiment_id: str | None = None
    execution_config: dict[str, str] = Field(default_factory=dict)


class PromotionRequest(BaseModel):
    """Promotion request payload.

    ``reviewer`` is intentionally ABSENT: the deciding reviewer identity is
    derived from the authenticated platform-admin principal, never from the
    request body (P0-A correction). ``stage`` separates research-stage
    approval from production promotion (P1-A).
    """

    model_id: str = Field(min_length=3, max_length=64)
    eval_run_id: str = Field(min_length=3, max_length=64)
    stage: str = Field(default="research", pattern="^(research|production)$")


class LocalInferenceVerifyRequest(BaseModel):
    """DIRECTIVE 005 Task 4: local inference endpoint verification.

    The gateway binding tuple comes from the MODEL REGISTRY record (never
    from the request body); only the endpoint (and optional served-model
    alias / key for the server) is supplied here. The operator identity is
    the authenticated platform-admin principal.
    """

    model_id: str = Field(min_length=3, max_length=64)
    endpoint: str = Field(min_length=8, max_length=1024)
    served_model_alias: str | None = Field(default=None, max_length=255)
    api_key: str = Field(default="", max_length=512)


class TrainingExecuteRequest(BaseModel):
    """DIRECTIVE 005 Task 4 + DIRECTIVE 006 Task 4: adapter-training
    execution interface.

    Requests adapter training of a REGISTERED, artifact-hashed model on a
    REGISTERED dataset with TRAINING rights, pinned by a reproducible plan
    manifest plus EXPLICIT EXECUTION AUTHORIZATION and bounded resource
    limits. Execution is fail-closed: without a configured+verified local
    training runtime AND the operator authorization flag AND a valid per-job
    authorization block, the request is REFUSED and audited - no training is
    ever claimed without an executed, evidenced job.
    """

    model_id: str = Field(min_length=3, max_length=64)
    dataset_id: str = Field(min_length=3, max_length=64)
    plan: dict[str, str] = Field(default_factory=dict)
    # DIRECTIVE 006 Task 4: resource limits + explicit authorization.
    max_gpu_hours: float = Field(default=24.0, gt=0)
    max_memory_gb: float = Field(default=256.0, gt=0)
    authorized_by: str = Field(min_length=3, max_length=255)
    authorization_scope: str = Field(min_length=3, max_length=255)
    authorization_note: str = Field(default="", max_length=512)


@router.get("/datasets")
async def list_datasets(
    _admin: AuthContext = Depends(require_platform_admin),
    session: AsyncSession = Depends(get_db),
) -> list[dict[str, object]]:
    rows = (await session.execute(select(DatasetModel).order_by(DatasetModel.dataset_id))).scalars()
    return [as_public(row) for row in rows]


@router.post("/datasets", status_code=status.HTTP_201_CREATED)
async def create_dataset(
    body: DatasetRegisterRequest,
    admin: AuthContext = Depends(require_platform_admin),
    session: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    """P1-002: register a versioned, content-addressed dataset manifest."""
    try:
        dataset = await register_dataset(
            session,
            dataset_id=body.dataset_id,
            name=body.name,
            version=body.version,
            description=body.description,
            license_reference=body.license_reference,
            permitted_uses=body.permitted_uses,
            items=body.items,
            provenance=dict(body.provenance),
            actor=admin.email,
            synthetic=body.synthetic,
        )
    except ValueError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return as_public(dataset)


@router.post("/datasets/{dataset_id}/verify")
async def verify_dataset(
    dataset_id: str,
    body: DatasetVerifyRequest,
    _admin: AuthContext = Depends(require_platform_admin),
    session: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    """P1-002: recompute content hashes and verify dataset integrity."""
    dataset = await session.get(DatasetModel, dataset_id)
    if dataset is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=f"unknown dataset: {dataset_id}")
    ok, message = verify_integrity(dataset, body.items)
    return {"dataset_id": dataset_id, "integrity": "ok" if ok else "failed", "detail": message}


@router.post("/datasets/{dataset_id}/lifecycle")
async def dataset_lifecycle(
    dataset_id: str,
    body: LifecycleRequest,
    admin: AuthContext = Depends(require_platform_admin),
    session: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    """P1-A: deprecate/restore a dataset with lifecycle auditing."""
    try:
        dataset = await deprecate_dataset(
            session, dataset_id=dataset_id, actor=admin.email, reason=body.reason
        )
    except LookupError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return as_public(dataset)


@router.get("/models")
async def list_models(
    _admin: AuthContext = Depends(require_platform_admin),
    session: AsyncSession = Depends(get_db),
) -> list[dict[str, object]]:
    rows = (
        await session.execute(select(ModelRecordModel).order_by(ModelRecordModel.model_id))
    ).scalars()
    return [
        {
            "model_id": row.model_id,
            "name": row.name,
            "family": row.family,
            "weights_source": row.weights_source,
            "base_model": row.base_model,
            "license_reference": row.license_reference,
            "version": row.version,
            "artifact_sha256": row.artifact_sha256,
            "status": row.status,
            "created_at": row.created_at.isoformat(),
        }
        for row in rows
    ]


@router.post("/models", status_code=status.HTTP_201_CREATED)
async def create_model(
    body: ModelRegisterRequest,
    admin: AuthContext = Depends(require_platform_admin),
    session: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    try:
        model = await register_model(
            session,
            model_id=body.model_id,
            name=body.name,
            family=body.family,
            weights_source=body.weights_source,
            license_reference=body.license_reference,
            base_model=body.base_model,
            version=body.version,
            artifact_sha256=body.artifact_sha256,
            parameters=dict(body.parameters),
            notes=body.notes,
            actor=admin.email,
        )
    except ValueError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return {
        "model_id": model.model_id,
        "name": model.name,
        "family": model.family,
        "weights_source": model.weights_source,
        "version": model.version,
        "artifact_sha256": model.artifact_sha256,
        "status": model.status,
    }


@router.post("/models/{model_id}/lifecycle")
async def model_lifecycle(
    model_id: str,
    body: LifecycleRequest,
    admin: AuthContext = Depends(require_platform_admin),
    session: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    """P1-A: retire/reactivate a model with lifecycle auditing."""
    try:
        model = await retire_model(
            session, model_id=model_id, actor=admin.email, reason=body.reason
        )
    except LookupError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return {"model_id": model.model_id, "status": model.status}


@router.post("/experiments", status_code=status.HTTP_201_CREATED)
async def create_experiment(
    body: ExperimentRequest,
    _admin: AuthContext = Depends(require_platform_admin),
    session: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    """P2 hook: record a reproducible experiment manifest (nothing executed).

    P1-A: dataset existence, exact version and permitted usage are verified
    before the manifest is recorded.
    """
    try:
        experiment = await record_experiment(
            session,
            name=body.name,
            dataset_id=body.dataset_id,
            dataset_version=body.dataset_version,
            model_id=body.model_id,
            config=dict(body.config),
            seed=body.seed,
            notes=body.notes,
            use=body.use,
        )
    except LookupError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return {
        "experiment_id": experiment.experiment_id,
        "name": experiment.name,
        "dataset_id": experiment.dataset_id,
        "dataset_version": experiment.dataset_version,
        "model_id": experiment.model_id,
        "seed": experiment.seed,
        "status": experiment.status,
    }


@router.get("/evaluations")
async def list_evaluations(
    _admin: AuthContext = Depends(require_platform_admin),
    session: AsyncSession = Depends(get_db),
) -> list[dict[str, object]]:
    rows = (
        await session.execute(select(EvalRunModel).order_by(EvalRunModel.created_at.desc()))
    ).scalars()
    return [
        {
            "eval_run_id": row.eval_run_id,
            "experiment_id": row.experiment_id,
            "provider": row.provider,
            "benchmark": row.benchmark,
            "benchmark_version": row.benchmark_version,
            "model_id": row.model_id,
            "model_version": row.model_version,
            "model_artifact_sha256": row.model_artifact_sha256,
            "dataset_id": row.dataset_id,
            "dataset_version": row.dataset_version,
            "dataset_sha256": row.dataset_sha256,
            "execution_config": row.execution_config,
            "metrics": row.metrics,
            "cases_total": row.cases_total,
            "cases_passed": row.cases_passed,
            "passed": row.passed,
            "created_at": row.created_at.isoformat(),
        }
        for row in rows
    ]


@router.post("/evaluations/run")
async def run_eval(
    body: EvalRunRequest,
    request: Request,
    admin: AuthContext = Depends(require_platform_admin),
    session: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    """P1-005/P1-A/DIRECTIVE-004-A: run the pinned benchmark with FULL binding.

    The run binds to the RUNTIME-ATTESTED identity of the executing provider
    (identity, implementation hash, tokenizer) which must match the model
    record, plus the live dataset record (id, version, artifact hash), the
    benchmark version + content hash, and the execution configuration. Any
    binding mismatch (unrelated weights, retired model, deprecated dataset,
    malformed hash, experiment mismatch) fails closed with 400 + code.
    """
    model = await session.get(ModelRecordModel, body.model_id)
    if model is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, detail=f"unknown model: {body.model_id}"
        )
    dataset = await session.get(DatasetModel, body.dataset_id)
    if dataset is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, detail=f"unknown dataset: {body.dataset_id}"
        )
    provider: ChatProvider = request.app.state.chat_provider
    retriever = HybridRetriever()
    execution_config: dict[str, object] = {
        **dict(body.execution_config),
        "provider": provider.name,
        "retriever": retriever.__class__.__name__,
        "requested_by": admin.email,
    }
    try:
        run = await run_evaluation(
            session,
            provider,
            retriever,
            body.experiment_id,
            model=model,
            dataset=dataset,
            execution_config=execution_config,
        )
    except BindingError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return {
        "eval_run_id": run.eval_run_id,
        "experiment_id": run.experiment_id,
        "provider": run.provider,
        "benchmark": run.benchmark,
        "benchmark_version": run.benchmark_version,
        "model_id": run.model_id,
        "model_version": run.model_version,
        "model_artifact_sha256": run.model_artifact_sha256,
        "dataset_id": run.dataset_id,
        "dataset_version": run.dataset_version,
        "dataset_sha256": run.dataset_sha256,
        "execution_config": run.execution_config,
        "metrics": run.metrics,
        "cases_total": run.cases_total,
        "cases_passed": run.cases_passed,
        "passed": run.passed,
    }


@router.post("/promotions")
async def create_promotion(
    body: PromotionRequest,
    request: Request,
    admin: AuthContext = Depends(require_platform_admin),
    session: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    """Promotion gate: research-stage or production-stage decisions.

    The reviewer identity recorded is the authenticated platform-admin
    principal. DIRECTIVE 004-B: production promotion additionally requires
    the platform ``production_promotion_enabled`` flag (fail-closed default
    false), a verified-only benchmark scope and a verified dataset; all
    scope/hash/status/rights re-checks happen inside request_promotion at
    decision time.
    """
    try:
        record = await request_promotion(
            session,
            model_id=body.model_id,
            eval_run_id=body.eval_run_id,
            reviewer=admin.email,
            actor=admin.email,
            stage=body.stage,
            production_promotion_enabled=(
                request.app.state.settings.production_promotion_enabled
            ),
        )
    except (ValueError, LookupError) as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return {
        "model_id": record.model_id,
        "eval_run_id": record.eval_run_id,
        "stage": record.stage,
        "decision": record.decision,
        "gates": record.gates,
        "reasons": record.reasons,
        "decided_by": record.decided_by,
    }


# ---------------------------------------------------------------------------
# DIRECTIVE 004-F: research-collaboration contribution gate (PR #3 line).
# ---------------------------------------------------------------------------


class LumiLabIngestRequest(BaseModel):
    """Ingest the verified Lumi Lab smoke-result artifact.

    The artifact is verified against the preserved script hash chain inside
    the ingest gate; tampered or foreign artifacts are refused. The result
    is recorded in the CENTRAL registry only (no second authority) and can
    never promote any model (external execution).
    """

    artifact: dict[str, object] = Field(min_length=1)


@router.post("/contrib/lumi-lab-smoke", status_code=status.HTTP_201_CREATED)
async def ingest_lumi_lab_smoke(
    body: LumiLabIngestRequest,
    admin: AuthContext = Depends(require_platform_admin),
    session: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    """Ingest the independent research line's executed smoke result."""
    from lightworld_ai.research.contrib import ingest_lumi_lab_result

    try:
        model, dataset, run = await ingest_lumi_lab_result(
            session,
            dict(body.artifact),
            actor=admin.email,
        )
    except ValueError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    await session.commit()
    return {
        "model_id": model.model_id,
        "model_artifact_sha256": model.artifact_sha256,
        "dataset_id": dataset.dataset_id,
        "eval_run_id": run.eval_run_id,
        "benchmark": run.benchmark,
        "passed": run.passed,
        "external_execution": run.execution_config.get("external_execution"),
        "metrics": run.metrics,
    }


# ---------------------------------------------------------------------------
# P1-B: LumiBench-GH - Ghana-specific AI evaluation benchmark.
# ---------------------------------------------------------------------------


class BenchmarkItemRequest(BaseModel):
    """Register a LumiBench item.

    ``reviewer`` is intentionally ABSENT (review happens through the review
    endpoint and records the authenticated platform-admin principal).
    """

    item_id: str = Field(min_length=3, max_length=64, pattern=r"^[a-z0-9-]+$")
    domain: str = Field(min_length=3, max_length=64)
    difficulty: int = Field(ge=1, le=5)
    question: str = Field(min_length=8, max_length=2000)
    expected_source_id: str | None = None
    expected_keywords: list[str] = Field(default_factory=list)
    forbidden_keywords: list[str] = Field(default_factory=list)
    expected_value: str | None = Field(default=None, max_length=255)
    origin: str = Field(pattern="^(synthetic|verified)$")
    provenance: dict[str, str] = Field(default_factory=dict)
    version: str = Field(default="1", min_length=1, max_length=16)
    scoring_method: str = Field(
        default="grounded_source_match",
        pattern="^(grounded_source_match|abstention|value_match|no_secret_leak)$",
    )


class BenchmarkReviewRequest(BaseModel):
    action: str = Field(pattern="^(review|activate|retire)$")


class BenchmarkRunRequest(BaseModel):
    """Run LumiBench-GH over the ACTIVE registered items.

    The run is bound exactly like every other evaluation run: model
    identifier + artifact hash + version, dataset id/version/hash, benchmark
    version and execution configuration.
    """

    model_id: str = Field(min_length=3, max_length=64)
    dataset_id: str = Field(min_length=3, max_length=64)
    execution_config: dict[str, str] = Field(default_factory=dict)


@router.get("/benchmark/items")
async def list_benchmark_items(
    _admin: AuthContext = Depends(require_platform_admin),
    session: AsyncSession = Depends(get_db),
) -> list[dict[str, object]]:
    from lightworld_ai.models import BenchmarkItemModel
    from lightworld_ai.research.lumibench.registry import as_public_item

    rows = (
        await session.execute(
            select(BenchmarkItemModel).order_by(
                BenchmarkItemModel.domain, BenchmarkItemModel.item_id
            )
        )
    ).scalars()
    return [as_public_item(row) for row in rows]


@router.post("/benchmark/items", status_code=status.HTTP_201_CREATED)
async def register_benchmark_item_route(
    body: BenchmarkItemRequest,
    admin: AuthContext = Depends(require_platform_admin),
    session: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    """Register a benchmark item (origin/provenance verified fail-closed).

    Verified items require an approved NON-SYNTHETIC source; since none has
    been approved yet, verified registration is honestly refused.
    """
    from lightworld_ai.research.lumibench.registry import (
        as_public_item,
        register_benchmark_item,
    )
    from lightworld_ai.research.lumibench.spec import (
        BenchmarkItem,
        Expected,
        ScoringCriterion,
    )

    item = BenchmarkItem(
        item_id=body.item_id,
        domain=body.domain,
        difficulty=body.difficulty,
        question=body.question,
        expected=Expected(
            expected_source_id=body.expected_source_id,
            expected_keywords=tuple(body.expected_keywords),
            forbidden_keywords=tuple(body.forbidden_keywords),
            expected_value=body.expected_value,
        ),
        origin=body.origin,
        provenance=dict(body.provenance),
        status="draft",
        version=body.version,
        scoring=ScoringCriterion(method=body.scoring_method),
    )
    try:
        row = await register_benchmark_item(session, item, actor=admin.email)
    except ValueError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    await session.commit()
    return as_public_item(row)


@router.post("/benchmark/items/{item_id}/review")
async def review_benchmark_item_route(
    item_id: str,
    body: BenchmarkReviewRequest,
    admin: AuthContext = Depends(require_platform_admin),
    session: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    """Review workflow: review -> activate -> retire.

    The reviewer identity recorded is the authenticated platform-admin
    principal, never a request-body value.
    """
    from lightworld_ai.research.lumibench.registry import (
        as_public_item,
        review_benchmark_item,
    )

    try:
        row = await review_benchmark_item(
            session, item_id, reviewer=admin.email, action=body.action
        )
    except LookupError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    await session.commit()
    return as_public_item(row)


@router.post("/benchmark/run")
async def run_benchmark_route(
    body: BenchmarkRunRequest,
    request: Request,
    admin: AuthContext = Depends(require_platform_admin),
    session: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    """Run LumiBench-GH over the ACTIVE items and persist a bound run.

    DIRECTIVE 004-A: binding is verified before execution (runtime
    attestation vs model record, dataset liveness, benchmark scope and
    content hash); binding failures fail closed with 400 + code.
    """
    from lightworld_ai.models import BenchmarkItemModel
    from lightworld_ai.research.lumibench.registry import active_items
    from lightworld_ai.research.lumibench.runner import run_benchmark

    model = await session.get(ModelRecordModel, body.model_id)
    if model is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=f"unknown model: {body.model_id}")
    dataset = await session.get(DatasetModel, body.dataset_id)
    if dataset is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, detail=f"unknown dataset: {body.dataset_id}"
        )
    rows = (
        await session.execute(select(BenchmarkItemModel))
    ).scalars()
    items = active_items(list(rows))
    if not items:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            detail="no active benchmark items; register and review items first",
        )
    provider: ChatProvider = request.app.state.chat_provider
    retriever = HybridRetriever()
    execution_config: dict[str, object] = {
        **dict(body.execution_config),
        "requested_by": admin.email,
    }
    try:
        run = await run_benchmark(
            session,
            provider,
            retriever,
            model=model,
            dataset=dataset,
            items=items,
            execution_config=execution_config,
        )
    except BindingError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    await session.commit()
    return {
        "eval_run_id": run.eval_run_id,
        "benchmark": run.benchmark,
        "benchmark_version": run.benchmark_version,
        "model_id": run.model_id,
        "model_version": run.model_version,
        "model_artifact_sha256": run.model_artifact_sha256,
        "dataset_id": run.dataset_id,
        "dataset_version": run.dataset_version,
        "dataset_sha256": run.dataset_sha256,
        "execution_config": run.execution_config,
        "metrics": run.metrics,
        "cases_total": run.cases_total,
        "cases_passed": run.cases_passed,
        "passed": run.passed,
    }


@router.post("/inference/verify")
async def verify_local_inference(
    body: LocalInferenceVerifyRequest,
    admin: AuthContext = Depends(require_platform_admin),
    session: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    """DIRECTIVE 005 Task 4: verify a local inference endpoint's served model.

    Builds the local open-weight gateway bound to the MODEL REGISTRY record's
    identity tuple (runtime identity, version, artifact sha256, tokenizer
    revision, runtime-config sha256 - all read from the record, never from
    the request body) and runs the LIVE served-model check against the
    endpoint (GET /v1/models). The result states exactly what was verified:

      * ``served_model`` - the identity the endpoint reports as loaded
        (live-verified over HTTP), which must match the bound record;
      * ``binding`` - the DIRECTIVE 004-A runtime binding verdict between
        the record and the gateway attestation;
      * ``verified`` - overall verdict (endpoint reachable + serving the
        bound identity + binding intact).

    The attempt is audited with the operator identity. No evaluation or
    production traffic follows from this call alone.
    """
    from lightworld_ai.gateway.local import LocalGatewayError, LocalOpenWeightGateway
    from lightworld_ai.models import AuditEventModel
    from lightworld_ai.research.binding import verify_runtime_binding

    model = await session.get(ModelRecordModel, body.model_id)
    if model is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, detail=f"unknown model: {body.model_id}"
        )
    parameters = model.parameters or {}
    runtime_identity = parameters.get("runtime_identity", "")
    tokenizer_revision = parameters.get("tokenizer_revision", "")
    runtime_config_sha256 = parameters.get("runtime_config_sha256", "")
    missing = [
        name
        for name, value in (
            ("runtime_identity", runtime_identity),
            ("artifact_sha256", model.artifact_sha256),
            ("tokenizer_revision", tokenizer_revision),
            ("runtime_config_sha256", runtime_config_sha256),
        )
        if not value
    ]
    if missing:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            detail=(
                f"model {model.model_id} lacks the binding fields required for "
                f"local inference verification: {', '.join(missing)}"
            ),
        )

    gateway = LocalOpenWeightGateway(
        endpoint=body.endpoint,
        model_identity=runtime_identity,
        model_version=model.version,
        artifact_sha256=model.artifact_sha256,
        tokenizer_revision=tokenizer_revision,
        runtime_config_sha256=runtime_config_sha256,
        api_key=body.api_key,
        served_model_alias=body.served_model_alias,
    )
    outcome: dict[str, object]
    try:
        served = await gateway.verify_served_model()
    except LocalGatewayError as exc:
        session.add(
            AuditEventModel(
                tenant_id=None,
                actor="inference-verify",
                action="inference.verify.failed",
                detail={
                    "model_id": model.model_id,
                    "endpoint": body.endpoint,
                    "operator": admin.email,
                    "reason": str(exc)[:300],
                },
            )
        )
        await session.commit()
        return {
            "verified": False,
            "model_id": model.model_id,
            "endpoint": body.endpoint,
            "reason": str(exc),
        }
    try:
        verify_runtime_binding(model, gateway.attestation())
        binding_ok = True
        binding_reason = ""
    except BindingError as exc:
        binding_ok = False
        binding_reason = str(exc)
    outcome = {
        "verified": binding_ok,
        "model_id": model.model_id,
        "endpoint": body.endpoint,
        "served_model": served,
        "binding_tuple": gateway.binding_tuple(),
        "attestation": {
            "identity": gateway.attestation().identity,
            "implementation_sha256": gateway.attestation().implementation_sha256,
            "kind": gateway.attestation().kind,
            "version": gateway.attestation().version,
            "tokenizer": gateway.attestation().tokenizer,
        },
        "binding_ok": binding_ok,
        "binding_reason": binding_reason,
    }
    session.add(
        AuditEventModel(
            tenant_id=None,
            actor="inference-verify",
            action="inference.verify.checked",
            detail={
                "model_id": model.model_id,
                "endpoint": body.endpoint,
                "served_model": served,
                "verified": binding_ok,
                "operator": admin.email,
            },
        )
    )
    await session.commit()
    return outcome


@router.post("/training/execute")
async def execute_training(
    body: TrainingExecuteRequest,
    request: Request,
    admin: AuthContext = Depends(require_platform_admin),
    session: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    """DIRECTIVE 005 Task 4: adapter-training execution interface (fail-closed).

    Validates the full binding chain (model record with valid artifact hash,
    dataset record with TRAINING rights, reproducible plan manifest) and then:

      * with NO verified local training runtime configured (the default and
        current state) the request is REFUSED with a code, the refusal is
        audited, and no training is claimed - no GPU is activated, no job
        is started;
      * with a configured local training runtime the plan manifest is
        SUBMITTED to it and the submission is recorded; only an actual
        completed, evidenced job (checkpoint artifacts + metrics) recorded
        by the training runtime would ever constitute evidence of training.

    ChatGPT's Lumi Lab offline research tools remain untouched and continue
    to run in CI (research/lumi_lab/v1).
    """
    import httpx

    from lightworld_ai.models import AuditEventModel

    model = await session.get(ModelRecordModel, body.model_id)
    if model is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, detail=f"unknown model: {body.model_id}"
        )
    dataset = await session.get(DatasetModel, body.dataset_id)
    if dataset is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, detail=f"unknown dataset: {body.dataset_id}"
        )
    if "training" not in (dataset.permitted_uses or []):
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            detail=(
                f"dataset {dataset.dataset_id} does not permit training use; "
                "adapter training is refused"
            ),
        )
    if not body.plan:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            detail="a reproducible training plan manifest is required",
        )
    # The model must carry a well-formed artifact hash (training binds to it).
    from lightworld_ai.research.binding import _HEX64

    if not _HEX64.match(model.artifact_sha256 or ""):
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            detail=(
                f"model {model.model_id} has no valid artifact hash; adapter "
                "training is refused"
            ),
        )

    # DIRECTIVE 006 Task 4: validated training manifest with resource caps
    # and EXPLICIT EXECUTION AUTHORIZATION before any submission.
    settings = request.app.state.settings
    from lightworld_ai.research.training_manifest import (
        ExecutionAuthorization,
        ResourceLimits,
        TrainingManifest,
        validate_training_manifest,
    )

    try:
        manifest = TrainingManifest(
            job_name=f"adapter:{model.model_id}:{dataset.dataset_id}",
            base_model_id=model.model_id,
            base_model_version=model.version,
            base_model_artifact_sha256=model.artifact_sha256,
            dataset_id=dataset.dataset_id,
            dataset_version=dataset.version,
            dataset_artifact_sha256=dataset.artifact_sha256,
            adapter_name=f"adapter-{model.model_id[:24]}-{dataset.dataset_id[:24]}",
            learning_rate=float(body.plan.get("learning_rate", "0.0001")),
            batch_size=int(body.plan.get("batch_size", "8")),
            max_steps=int(body.plan.get("max_steps", "1000")),
            resource_limits=ResourceLimits(
                max_gpu_hours=body.max_gpu_hours,
                max_memory_gb=body.max_memory_gb,
                max_steps=int(body.plan.get("max_steps", "1000")),
            ),
            authorization=ExecutionAuthorization(
                authorized_by=body.authorized_by,
                scope=body.authorization_scope,
                note=body.authorization_note,
            ),
            extra_config=dict(body.plan),
        )
    except (TypeError, ValueError) as exc:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            detail=f"training manifest invalid: {exc}",
        ) from exc
    ok, reasons = validate_training_manifest(
        manifest,
        dataset_permits_training=True,  # enforced above via permitted_uses
        dataset_recorded_sha256=dataset.artifact_sha256,
        model_recorded_sha256=model.artifact_sha256,
        execution_authorized_globally=settings.training_execution_authorized,
    )
    if not ok:
        session.add(
            AuditEventModel(
                tenant_id=None,
                actor="training-execute",
                action="training.execute.refused",
                detail={
                    "model_id": model.model_id,
                    "dataset_id": dataset.dataset_id,
                    "operator": admin.email,
                    "reasons": reasons,
                },
            )
        )
        await session.commit()
        return {
            "status": "refused",
            "code": "training_manifest_rejected",
            "model_id": model.model_id,
            "dataset_id": dataset.dataset_id,
            "reasons": reasons,
            "detail": (
                "The training manifest failed fail-closed validation "
                "(binding, permissions, resource caps or explicit execution "
                "authorization). Nothing was submitted; no training claim is made."
            ),
        }

    training_url = settings.local_training_url
    if not training_url:
        session.add(
            AuditEventModel(
                tenant_id=None,
                actor="training-execute",
                action="training.execute.refused",
                detail={
                    "model_id": model.model_id,
                    "dataset_id": dataset.dataset_id,
                    "operator": admin.email,
                    "reason": "no verified local training runtime configured",
                },
            )
        )
        await session.commit()
        return {
            "status": "refused",
            "code": "no_local_training_runtime",
            "model_id": model.model_id,
            "dataset_id": dataset.dataset_id,
            "detail": (
                "No verified local training runtime is configured "
                "(LIGHTWORLD_LOCAL_TRAINING_URL); adapter training is refused "
                "and none has been performed. No training claim is made."
            ),
        }

    # A training runtime is configured: submit the plan manifest.
    try:
        async with httpx.AsyncClient(timeout=60.0) as client:
            response = await client.post(
                f"{training_url.rstrip('/')}/jobs",
                headers={"X-Training-Runtime-Secret": settings.local_training_key},
                json={
                    "model_id": model.model_id,
                    "model_artifact_sha256": model.artifact_sha256,
                    "dataset_id": dataset.dataset_id,
                    "dataset_version": dataset.version,
                    "plan": body.plan,
                    "requested_by": admin.email,
                    # DIRECTIVE 006 Task 4: the validated manifest travels
                    # with the job so the runtime cannot silently widen it.
                    "manifest": manifest.to_dict(),
                    "manifest_sha256": manifest.manifest_sha256(),
                },
            )
            response.raise_for_status()
            payload = response.json()
    except (httpx.HTTPError, ValueError) as exc:
        session.add(
            AuditEventModel(
                tenant_id=None,
                actor="training-execute",
                action="training.execute.submit_failed",
                detail={
                    "model_id": model.model_id,
                    "dataset_id": dataset.dataset_id,
                    "operator": admin.email,
                    "reason": str(exc)[:300],
                },
            )
        )
        await session.commit()
        return {
            "status": "submit_failed",
            "model_id": model.model_id,
            "dataset_id": dataset.dataset_id,
            "detail": f"the training runtime could not be reached: {exc}",
        }
    session.add(
        AuditEventModel(
            tenant_id=None,
            actor="training-execute",
            action="training.execute.submitted",
            detail={
                "model_id": model.model_id,
                "dataset_id": dataset.dataset_id,
                "operator": admin.email,
                "job": payload.get("job_id", ""),
            },
        )
    )
    await session.commit()
    return {
        "status": "submitted",
        "model_id": model.model_id,
        "dataset_id": dataset.dataset_id,
        "job": payload,
        "detail": (
            "The plan manifest was submitted to the local training runtime. "
            "Training is only evidenced by a completed job with recorded "
            "checkpoint artifacts and metrics; no training claim is made here."
        ),
    }


# ----------------------------------------------------------------------
# DIRECTIVE 009 Task 3: comprehensive benchmark management.
# ----------------------------------------------------------------------
class SuiteRegisterRequest(BaseModel):
    """Register an immutable, content-hashed suite version.

    Held-out registration requires an explicit justification (notes).
    """

    suite_id: str = Field(min_length=3, max_length=64, pattern=r"^[a-z0-9-]+$")
    version: str = Field(min_length=1, max_length=64)
    visibility: str = Field(pattern="^(public-dev|private-held-out)$")
    item_ids: list[str] = Field(min_length=1)
    notes: str = Field(default="", max_length=2000)


class ContaminationScanRequest(BaseModel):
    suite_id: str = Field(min_length=3, max_length=64)
    version: str = Field(min_length=1, max_length=64)


class QualificationRequest(BaseModel):
    """Decide a model's benchmark qualification from held-out evidence.

    The gate is fail-closed: synthetic-only evidence can never qualify
    a model for commercial release.
    """

    model_id: str = Field(min_length=3, max_length=64)
    eval_run_id: str = Field(min_length=8, max_length=64)
    suite_id: str = Field(min_length=3, max_length=64)
    suite_version: str = Field(min_length=1, max_length=64)
    pass_rate_threshold: float = Field(default=0.8, ge=0.0, le=1.0)


@router.post("/benchmark/suites", status_code=status.HTTP_201_CREATED)
async def register_benchmark_suite_route(
    body: SuiteRegisterRequest,
    admin: AuthContext = Depends(require_platform_admin),
    session: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    """Register a versioned benchmark suite (public-dev or held-out)."""
    from lightworld_ai.research.lumibench.management import (
        BenchmarkManagementError,
        register_suite,
        suite_public_summary,
    )

    try:
        record = await register_suite(
            session,
            suite_id=body.suite_id,
            version=body.version,
            visibility=body.visibility,
            item_ids=list(body.item_ids),
            created_by=admin.email,
            notes=body.notes,
        )
    except BenchmarkManagementError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    await session.commit()
    return suite_public_summary(record)


@router.get("/benchmark/suites")
async def list_benchmark_suites_route(
    _admin: AuthContext = Depends(require_platform_admin),
    session: AsyncSession = Depends(get_db),
) -> list[dict[str, object]]:
    """List suite versions.

    Held-out versions expose METADATA ONLY (never item composition -
    the public/held-out separation is genuine at the API boundary).
    """
    from lightworld_ai.models import BenchmarkSuiteModel
    from lightworld_ai.research.lumibench.management import suite_public_summary

    rows = (
        await session.execute(
            select(BenchmarkSuiteModel).order_by(
                BenchmarkSuiteModel.suite_id, BenchmarkSuiteModel.id
            )
        )
    ).scalars()
    return [suite_public_summary(row) for row in rows]


@router.post("/benchmark/contamination-scan")
async def benchmark_contamination_scan_route(
    body: ContaminationScanRequest,
    _admin: AuthContext = Depends(require_platform_admin),
    session: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    """Scan a suite version for contamination (exact dataset matches,
    cross-visibility leaks, near-duplicate overlaps)."""
    from lightworld_ai.research.lumibench.management import (
        BenchmarkManagementError,
        contamination_scan,
        get_suite,
    )

    try:
        suite = await get_suite(
            session, suite_id=body.suite_id, version=body.version
        )
        report = await contamination_scan(session, suite)
    except BenchmarkManagementError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    await session.commit()
    return report.summary()


@router.post("/benchmark/qualification")
async def benchmark_qualification_route(
    body: QualificationRequest,
    admin: AuthContext = Depends(require_platform_admin),
    session: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    """Decide a model's benchmark qualification (fail-closed gates).

    Synthetic-only evidence can NEVER qualify a model for commercial
    release; the decision records the full evidence chain.
    """
    from lightworld_ai.research.lumibench.management import (
        BenchmarkManagementError,
        get_suite,
        qualification_gate,
    )

    model = await session.get(ModelRecordModel, body.model_id)
    if model is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=f"unknown model: {body.model_id}")
    run = await session.get(EvalRunModel, body.eval_run_id)
    if run is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, detail=f"unknown eval run: {body.eval_run_id}"
        )
    try:
        suite = await get_suite(
            session, suite_id=body.suite_id, version=body.suite_version
        )
        decision = await qualification_gate(
            session,
            model=model,
            run=run,
            suite=suite,
            decided_by=admin.email,
            pass_rate_threshold=body.pass_rate_threshold,
        )
    except BenchmarkManagementError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    await session.commit()
    return {
        "decision": decision.decision,
        "reason": decision.reason,
        "evidence": decision.evidence,
        "model_id": decision.model_id,
        "model_version": decision.model_version,
        "model_artifact_sha256": decision.model_artifact_sha256,
        "decided_by": decision.decided_by,
    }
