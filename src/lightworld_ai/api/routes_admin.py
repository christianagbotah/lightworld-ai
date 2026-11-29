"""Admin endpoints: source approval workflow and audit trail."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from lightworld_ai.api.deps import AuthContext, get_db, require_admin
from lightworld_ai.api.schemas import (
    SourceDecisionRequest,
    SourcePublic,
    SourceRegisterRequest,
)
from lightworld_ai.knowledge.registry import decide_source, register_source, seed_synthetic_fixtures
from lightworld_ai.models import AuditEventModel, SourceModel

router = APIRouter(prefix="/admin", tags=["admin"])


def _public(row: SourceModel) -> SourcePublic:
    return SourcePublic(
        source_id=row.source_id,
        title=row.title,
        publisher=row.publisher,
        url=row.url,
        license_reference=row.license_reference,
        approved_uses=list(row.approved_uses or []),
        synthetic=row.synthetic,
        status=row.status,
        reviewer=row.reviewer,
        content_version=row.content_version,
        refreshed_at=row.refreshed_at.isoformat() if row.refreshed_at else "",
    )


@router.get("/sources", response_model=list[SourcePublic])
async def admin_list_sources(
    _admin: AuthContext = Depends(require_admin),
    session: AsyncSession = Depends(get_db),
) -> list[SourcePublic]:
    rows = (
        await session.execute(select(SourceModel).order_by(SourceModel.source_id))
    ).scalars()
    return [_public(row) for row in rows]


@router.post(
    "/sources", response_model=SourcePublic, status_code=status.HTTP_201_CREATED
)
async def admin_register_source(
    body: SourceRegisterRequest,
    admin: AuthContext = Depends(require_admin),
    session: AsyncSession = Depends(get_db),
) -> SourcePublic:
    """P1-002: register a candidate source; approval is a separate decision."""
    try:
        model = await register_source(
            session,
            source_id=body.source_id,
            title=body.title,
            publisher=body.publisher,
            url=body.url,
            license_reference=body.license_reference,
            proposed_uses=body.proposed_uses,
            actor=admin.email,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return _public(model)


@router.post("/sources/{source_id}/decision", response_model=SourcePublic)
async def admin_decide_source(
    source_id: str,
    body: SourceDecisionRequest,
    admin: AuthContext = Depends(require_admin),
    session: AsyncSession = Depends(get_db),
) -> SourcePublic:
    """P1-002: approve/deny with the fail-closed permission contract applied."""
    try:
        model = await decide_source(
            session,
            source_id,
            decision=body.decision,
            reviewer=body.reviewer,
            approved_uses=body.approved_uses,
            actor=admin.email,
        )
    except ValueError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except LookupError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return _public(model)


@router.post("/fixtures/seed", response_model=list[str])
async def admin_seed_fixtures(
    _admin: AuthContext = Depends(require_admin),
    session: AsyncSession = Depends(get_db),
) -> list[str]:
    """Seed the clearly-labelled synthetic fixtures (idempotent)."""
    return await seed_synthetic_fixtures(session)


@router.get("/audit")
async def admin_audit(
    _admin: AuthContext = Depends(require_admin),
    session: AsyncSession = Depends(get_db),
) -> list[dict[str, object]]:
    rows = (
        await session.execute(
            select(AuditEventModel).order_by(AuditEventModel.id.desc()).limit(200)
        )
    ).scalars()
    return [
        {
            "id": row.id,
            "tenant_id": row.tenant_id,
            "actor": row.actor,
            "action": row.action,
            "detail": row.detail,
            "created_at": row.created_at.isoformat(),
        }
        for row in rows
    ]
