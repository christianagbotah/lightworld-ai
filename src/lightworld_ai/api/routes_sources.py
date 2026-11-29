"""Approved-source listing for the frontend sources panel."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from lightworld_ai.api.deps import AuthContext, get_current_user, get_db
from lightworld_ai.api.schemas import SourcePublic
from lightworld_ai.models import SourceModel

router = APIRouter(prefix="/sources", tags=["sources"])


@router.get("", response_model=list[SourcePublic])
async def list_sources(
    _user: AuthContext = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> list[SourcePublic]:
    """List the approved-source registry. Synthetic fixtures are flagged as such.

    Only sources the fail-closed permission contract permits for retrieval
    appear in grounded answers; this listing shows the registry state.
    """
    rows = (
        await session.execute(
            select(SourceModel).order_by(SourceModel.source_id)
        )
    ).scalars()
    return [
        SourcePublic(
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
        for row in rows
    ]
