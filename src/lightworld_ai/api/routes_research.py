"""Admin research endpoints: datasets, model registry, evaluation runs,
experiment manifests and promotion gates."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from lightworld_ai.api.deps import AuthContext, get_db, require_admin
from lightworld_ai.gateway.base import ChatProvider
from lightworld_ai.knowledge.retrieval import HybridRetriever
from lightworld_ai.models import DatasetModel, EvalRunModel, ModelRecordModel
from lightworld_ai.research.datasets import as_public, register_dataset, verify_integrity
from lightworld_ai.research.evaluation import run_evaluation
from lightworld_ai.research.registry import (
    record_experiment,
    register_model,
    request_promotion,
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


class DatasetVerifyRequest(BaseModel):
    items: list[str] = Field(min_length=1)


class ModelRegisterRequest(BaseModel):
    model_id: str = Field(min_length=3, max_length=64, pattern=r"^[a-z0-9-]+$")
    name: str = Field(min_length=3, max_length=255)
    family: str = Field(min_length=1, max_length=255)
    weights_source: str = Field(
        pattern=r"^(provider-external|open-weights-upstream|lightworld-adapter)$"
    )
    license_reference: str = Field(min_length=3, max_length=255)
    base_model: str | None = Field(default=None, max_length=255)
    parameters: dict[str, str] = Field(default_factory=dict)
    notes: str = Field(default="", max_length=2000)


class ExperimentRequest(BaseModel):
    name: str = Field(min_length=3, max_length=255)
    dataset_id: str = Field(min_length=3, max_length=64)
    dataset_version: str = Field(min_length=1, max_length=64)
    model_id: str = Field(min_length=3, max_length=64)
    config: dict[str, str] = Field(default_factory=dict)
    seed: int = Field(default=0, ge=0)
    notes: str = Field(default="", max_length=2000)


class EvalRunRequest(BaseModel):
    experiment_id: str | None = None


class PromotionRequest(BaseModel):
    model_id: str = Field(min_length=3, max_length=64)
    eval_run_id: str = Field(min_length=3, max_length=64)
    reviewer: str = Field(min_length=1, max_length=255)


@router.get("/datasets")
async def list_datasets(
    _admin: AuthContext = Depends(require_admin),
    session: AsyncSession = Depends(get_db),
) -> list[dict[str, object]]:
    rows = (await session.execute(select(DatasetModel).order_by(DatasetModel.dataset_id))).scalars()
    return [as_public(row) for row in rows]


@router.post("/datasets", status_code=status.HTTP_201_CREATED)
async def create_dataset(
    body: DatasetRegisterRequest,
    admin: AuthContext = Depends(require_admin),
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
        )
    except ValueError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return as_public(dataset)


@router.post("/datasets/{dataset_id}/verify")
async def verify_dataset(
    dataset_id: str,
    body: DatasetVerifyRequest,
    _admin: AuthContext = Depends(require_admin),
    session: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    """P1-002: recompute content hashes and verify dataset integrity."""
    dataset = await session.get(DatasetModel, dataset_id)
    if dataset is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=f"unknown dataset: {dataset_id}")
    ok, message = verify_integrity(dataset, body.items)
    return {"dataset_id": dataset_id, "integrity": "ok" if ok else "failed", "detail": message}


@router.get("/models")
async def list_models(
    _admin: AuthContext = Depends(require_admin),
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
            "status": row.status,
            "created_at": row.created_at.isoformat(),
        }
        for row in rows
    ]


@router.post("/models", status_code=status.HTTP_201_CREATED)
async def create_model(
    body: ModelRegisterRequest,
    admin: AuthContext = Depends(require_admin),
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
        "status": model.status,
    }


@router.post("/experiments", status_code=status.HTTP_201_CREATED)
async def create_experiment(
    body: ExperimentRequest,
    _admin: AuthContext = Depends(require_admin),
    session: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    """P2 hook: record a reproducible experiment manifest (nothing executed)."""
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
        )
    except LookupError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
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
    _admin: AuthContext = Depends(require_admin),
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
    _admin: AuthContext = Depends(require_admin),
    session: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    """P1-005: run the pinned Ghana synthetic benchmark and persist results."""
    provider: ChatProvider = request.app.state.chat_provider
    retriever = HybridRetriever()
    run = await run_evaluation(
        session, provider, retriever, experiment_id=body.experiment_id
    )
    return {
        "eval_run_id": run.eval_run_id,
        "experiment_id": run.experiment_id,
        "provider": run.provider,
        "benchmark": run.benchmark,
        "metrics": run.metrics,
        "cases_total": run.cases_total,
        "cases_passed": run.cases_passed,
        "passed": run.passed,
    }


@router.post("/promotions")
async def create_promotion(
    body: PromotionRequest,
    admin: AuthContext = Depends(require_admin),
    session: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    """Promotion gate: promote only with all gates green; otherwise record
    a rejection with machine-readable reasons."""
    try:
        record = await request_promotion(
            session,
            model_id=body.model_id,
            eval_run_id=body.eval_run_id,
            reviewer=body.reviewer,
            actor=admin.email,
        )
    except (ValueError, LookupError) as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return {
        "model_id": record.model_id,
        "eval_run_id": record.eval_run_id,
        "decision": record.decision,
        "gates": record.gates,
        "reasons": record.reasons,
        "decided_by": record.decided_by,
    }
