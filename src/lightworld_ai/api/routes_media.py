"""Media workspace endpoints (DIRECTIVE 007 Task 6).

Honest surface: capability status, provider-gated job submission (409
refusal when no provider exists), job tracking with cancellation and
progress, tenant-isolated asset download with provenance.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from lightworld_ai.api.deps import AuthContext, get_current_user, get_db
from lightworld_ai.media import jobs as media_jobs
from lightworld_ai.media.providers import (
    MediaProviderRegistry,
    MediaProviderUnavailable,
)
from lightworld_ai.models import MediaAssetModel

router = APIRouter(prefix="/media", tags=["studio-voice-vision"])

MAX_PARAMS_JSON_CHARS = 8_000


def _registry(request: Request) -> MediaProviderRegistry:
    registry: MediaProviderRegistry | None = getattr(
        request.app.state, "media_provider_registry", None
    )
    if registry is None:
        registry = MediaProviderRegistry()
        request.app.state.media_provider_registry = registry
    return registry


@router.get("/capabilities")
async def capabilities(request: Request) -> dict[str, object]:
    """The honest capability matrix (empty registry by default)."""
    return {
        "capabilities": _registry(request).status(),
        "note": (
            "Interfaces for every capability exist with full job tracking, "
            "cancellation, progress reporting, provenance and budgets - but "
            "no media provider is configured by default. Nothing is "
            "generated and no output is ever simulated."
        ),
    }


@router.get("/models/catalog")
async def researched_model_catalog(request: Request) -> dict[str, object]:
    """DIRECTIVE 008 Task 5: the researched open-weight model catalog.

    Research-only: commercially usable candidates (license-verified) and
    explicitly EXCLUDED non-commercial candidates, per capability, with the
    runtime adapters that exist for them. Nothing here is activated, and
    no model was downloaded during the research.
    """
    from lightworld_ai.media.adapters import catalog_payload

    return {
        "catalog": catalog_payload(),
        "research_date": "2026-11-30",
        "source_doc": "docs/MULTIMODAL_MODEL_RESEARCH.md",
        "note": (
            "Researched candidates with verified licenses; runtime "
            "adapters bind LOCAL operator-provisioned weights only "
            "(no auto-download, no paid services, none activated)."
        ),
    }


class JobSubmit(BaseModel):
    capability: str = Field(min_length=1, max_length=40)
    params: dict[str, Any] = Field(default_factory=dict)


@router.post("/jobs", status_code=status.HTTP_202_ACCEPTED)
async def submit_job(
    body: JobSubmit,
    request: Request,
    user: AuthContext = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    """Submit a media job. Refuses 409 when no provider is configured -
    the platform never pretends to generate media."""
    if len(str(body.params)) > MAX_PARAMS_JSON_CHARS:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, detail="params payload too large"
        )
    registry = _registry(request)
    try:
        provider = registry.provider_for(body.capability)
    except MediaProviderUnavailable as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, detail=exc.reason) from exc
    settings = request.app.state.settings
    budgets = media_jobs.MediaBudgets(
        max_concurrent=int(getattr(settings, "media_max_concurrent_jobs", 2)),
        max_per_day=int(getattr(settings, "media_max_jobs_per_day", 20)),
        max_asset_bytes=int(getattr(settings, "media_max_asset_bytes", 50 * 1024 * 1024)),
    )
    try:
        job = await media_jobs.submit_job(
            session,
            tenant_id=user.tenant_id,
            user_id=user.user_id,
            capability=body.capability,
            params=body.params,
            provider_name=provider.name,
            budgets=budgets,
        )
    except media_jobs.MediaJobError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    await session.commit()
    return media_jobs.public_job(job)


@router.get("/jobs")
async def list_jobs(
    user: AuthContext = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    rows = await media_jobs.tenant_jobs(session, user.tenant_id)
    return {"jobs": [media_jobs.public_job(row) for row in rows]}


@router.get("/jobs/{job_id}")
async def job_detail(
    job_id: str,
    user: AuthContext = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    try:
        row = await media_jobs.tenant_job(session, user.tenant_id, job_id)
    except media_jobs.MediaJobError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return media_jobs.public_job(row)


@router.post("/jobs/{job_id}/cancel")
async def cancel_job(
    job_id: str,
    user: AuthContext = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    try:
        row = await media_jobs.cancel_job(session, user.tenant_id, job_id)
    except media_jobs.MediaJobError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    await session.commit()
    return media_jobs.public_job(row)


class AssetPublic(BaseModel):
    asset_id: str
    filename: str
    media_type: str
    size_bytes: int
    sha256: str
    provenance: dict
    created_at: str


def _public_asset(row: MediaAssetModel) -> AssetPublic:
    return AssetPublic(
        asset_id=row.id,
        filename=row.filename,
        media_type=row.media_type,
        size_bytes=row.size_bytes,
        sha256=row.sha256,
        provenance=dict(row.provenance or {}),
        created_at=row.created_at.isoformat() if row.created_at else "",
    )


@router.get("/assets/{asset_id}/blob")
async def asset_blob(
    asset_id: str,
    request: Request,
    user: AuthContext = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> object:
    row = await session.get(MediaAssetModel, asset_id)
    if row is None or row.tenant_id != user.tenant_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="asset not found")
    root = Path(str(request.app.state.settings.media_storage_root))
    try:
        payload = media_jobs.read_asset(root, user.tenant_id, row.sha256)
    except media_jobs.MediaJobError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    from fastapi.responses import Response

    return Response(
        content=payload,
        media_type=row.media_type,
        headers={"X-Content-Type-Options": "nosniff"},
    )


@router.get("/assets/{asset_id}")
async def asset_detail(
    asset_id: str,
    user: AuthContext = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> AssetPublic:
    row = await session.get(MediaAssetModel, asset_id)
    if row is None or row.tenant_id != user.tenant_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="asset not found")
    return _public_asset(row)
