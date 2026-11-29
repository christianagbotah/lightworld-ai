"""Conversation CRUD, tenant-isolated."""
from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from lightworld_ai.api.deps import AuthContext, get_current_user, get_db
from lightworld_ai.api.schemas import (
    CitationPublic,
    MessagePublic,
    SessionCreate,
    SessionDetail,
    SessionSummary,
)
from lightworld_ai.models import ChatSessionModel, MessageModel

router = APIRouter(prefix="/sessions", tags=["sessions"])


async def _get_owned_session(
    session_id: str, user: AuthContext, session: AsyncSession
) -> ChatSessionModel:
    """Tenant isolation: a session is only visible to its own tenant."""
    model = await session.get(ChatSessionModel, session_id)
    if model is None or model.tenant_id != user.tenant_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="session not found"
        )
    return model


@router.get("", response_model=list[SessionSummary])
async def list_sessions(
    user: AuthContext = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> list[SessionSummary]:
    stmt = (
        select(
            ChatSessionModel.id,
            ChatSessionModel.title,
            ChatSessionModel.created_at,
            ChatSessionModel.updated_at,
            func.count(MessageModel.id).label("message_count"),
        )
        .outerjoin(MessageModel, MessageModel.session_id == ChatSessionModel.id)
        .where(ChatSessionModel.tenant_id == user.tenant_id)
        .group_by(ChatSessionModel.id)
        .order_by(ChatSessionModel.updated_at.desc())
    )
    rows = (await session.execute(stmt)).all()
    return [
        SessionSummary(
            session_id=row.id,
            title=row.title,
            created_at=row.created_at.isoformat(),
            updated_at=row.updated_at.isoformat(),
            message_count=int(row.message_count),
        )
        for row in rows
    ]


@router.post("", response_model=SessionSummary, status_code=status.HTTP_201_CREATED)
async def create_session(
    body: SessionCreate,
    user: AuthContext = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> SessionSummary:
    model = ChatSessionModel(
        id=str(uuid.uuid4()),
        tenant_id=user.tenant_id,
        user_id=user.user_id,
        title=(body.title or "New conversation")[:255],
    )
    session.add(model)
    await session.flush()
    return SessionSummary(
        session_id=model.id,
        title=model.title,
        created_at=model.created_at.isoformat(),
        updated_at=model.updated_at.isoformat(),
        message_count=0,
    )


@router.get("/{session_id}", response_model=SessionDetail)
async def get_session(
    session_id: str,
    user: AuthContext = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> SessionDetail:
    model = await _get_owned_session(session_id, user, session)
    messages = (
        await session.execute(
            select(MessageModel)
            .where(MessageModel.session_id == model.id)
            .order_by(MessageModel.created_at, MessageModel.id)
        )
    ).scalars()
    return SessionDetail(
        session_id=model.id,
        title=model.title,
        created_at=model.created_at.isoformat(),
        updated_at=model.updated_at.isoformat(),
        messages=[
            MessagePublic(
                message_id=m.id,
                role=m.role,
                content=m.content,
                citations=[
                    CitationPublic.model_validate(c) for c in (m.citations or [])
                ],
                provider=m.provider,
                grounded=m.grounded,
                interrupted=bool(getattr(m, "interrupted", False)),
                created_at=m.created_at.isoformat(),
            )
            for m in messages
        ],
    )


@router.delete("/{session_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_session(
    session_id: str,
    user: AuthContext = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> None:
    model = await _get_owned_session(session_id, user, session)
    await session.execute(
        MessageModel.__table__.delete().where(  # type: ignore[attr-defined]
            MessageModel.session_id == model.id
        )
    )
    await session.delete(model)
    await session.flush()
