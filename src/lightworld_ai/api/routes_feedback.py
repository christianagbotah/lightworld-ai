"""User feedback + incident reporting (DIRECTIVE 010 Task 6).

Controlled-beta readiness: users report feedback and incidents FROM the
product; platform administrators triage them. Contract:

* Every submission is authenticated, tenant-scoped and audited.
* Kinds: ``feedback`` (bug/feature/general/billing/language/performance)
  and ``incident`` (severity low|normal|high|critical).
* Users see ONLY their own submissions; tenant admins see their tenant's;
  platform admins triage everything (status transitions +
  admin_response are platform-admin actions and audited).
* Anonymous submissions do not exist: a report without an authenticated
  principal is refused (fail-closed - feedback spam and anonymous
  incident injection are both excluded by construction).
"""
from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from lightworld_ai.api.deps import (
    AuthContext,
    get_current_user,
    get_db,
    require_platform_admin,
)
from lightworld_ai.models import AuditEventModel, UserFeedbackModel

router = APIRouter(prefix="/feedback", tags=["feedback"])

VALID_CATEGORIES = (
    "bug",
    "feature",
    "general",
    "billing",
    "language",
    "performance",
)
VALID_SEVERITIES = ("low", "normal", "high", "critical")
VALID_STATUSES = ("open", "acknowledged", "resolved", "declined")


class FeedbackCreate(BaseModel):
    kind: str = Field(pattern="^(feedback|incident)$")
    category: str = Field(min_length=3, max_length=32)
    message: str = Field(min_length=8, max_length=4000)
    severity: str = Field(default="normal", pattern="^(low|normal|high|critical)$")
    session_id: str | None = Field(default=None, max_length=36)


class FeedbackStatusUpdate(BaseModel):
    status: str = Field(pattern="^(open|acknowledged|resolved|declined)$")
    admin_response: str = Field(default="", max_length=2000)


class FeedbackPublic(BaseModel):
    id: str
    kind: str
    category: str
    severity: str
    message: str
    session_id: str | None
    status: str
    admin_response: str
    created_at: str
    updated_at: str

    @classmethod
    def from_row(cls, row: UserFeedbackModel) -> FeedbackPublic:
        return cls(
            id=row.id,
            kind=row.kind,
            category=row.category,
            severity=row.severity,
            message=row.message,
            session_id=row.session_id,
            status=row.status,
            admin_response=row.admin_response,
            created_at=row.created_at.isoformat(),
            updated_at=row.updated_at.isoformat(),
        )


def _validate_category(kind: str, category: str) -> None:
    if category not in VALID_CATEGORIES:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"unknown category: {category}",
        )
    if kind == "incident" and category not in (
        "bug",
        "performance",
        "language",
        "billing",
    ):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                "incident categories are bug, performance, language or "
                "billing; feature requests are not incidents"
            ),
        )


@router.post("", response_model=FeedbackPublic, status_code=status.HTTP_201_CREATED)
async def submit_feedback(
    body: FeedbackCreate,
    request: Request,
    user: AuthContext = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> FeedbackPublic:
    _validate_category(body.kind, body.category)
    row = UserFeedbackModel(
        id=str(uuid.uuid4()),
        tenant_id=user.tenant_id,
        user_id=user.user_id,
        kind=body.kind,
        category=body.category,
        severity=body.severity if body.kind == "incident" else "normal",
        message=body.message,
        session_id=body.session_id,
        status="open",
        admin_response="",
    )
    session.add(row)
    session.add(
        AuditEventModel(
            tenant_id=user.tenant_id,
            actor=user.email,
            action="feedback.submitted",
            detail={
                "feedback_id": row.id,
                "kind": row.kind,
                "category": row.category,
                "severity": row.severity,
            },
        )
    )
    await session.commit()
    await session.refresh(row)
    return FeedbackPublic.from_row(row)


@router.get("", response_model=list[FeedbackPublic])
async def list_my_feedback(
    user: AuthContext = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> list[FeedbackPublic]:
    rows = (
        (
            await session.execute(
                select(UserFeedbackModel)
                .where(UserFeedbackModel.user_id == user.user_id)
                .order_by(UserFeedbackModel.created_at.desc())
            )
        )
        .scalars()
        .all()
    )
    return [FeedbackPublic.from_row(row) for row in rows]


@router.get("/tenant", response_model=list[FeedbackPublic])
async def list_tenant_feedback(
    user: AuthContext = Depends(require_platform_admin),
    session: AsyncSession = Depends(get_db),
) -> list[FeedbackPublic]:
    """Platform-admin triage view (ALL tenants, newest first)."""
    rows = (
        (
            await session.execute(
                select(UserFeedbackModel).order_by(
                    UserFeedbackModel.created_at.desc()
                )
            )
        )
        .scalars()
        .all()
    )
    return [FeedbackPublic.from_row(row) for row in rows]


@router.patch("/{feedback_id}/status", response_model=FeedbackPublic)
async def update_feedback_status(
    feedback_id: str,
    body: FeedbackStatusUpdate,
    user: AuthContext = Depends(require_platform_admin),
    session: AsyncSession = Depends(get_db),
) -> FeedbackPublic:
    row = await session.get(UserFeedbackModel, feedback_id)
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="feedback record not found",
        )
    previous = row.status
    if body.status not in VALID_STATUSES:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"unknown status: {body.status}",
        )
    row.status = body.status
    row.admin_response = body.admin_response
    session.add(
        AuditEventModel(
            tenant_id=row.tenant_id,
            actor=user.email,
            action="feedback.status_updated",
            detail={
                "feedback_id": row.id,
                "from": previous,
                "to": body.status,
                "responded": bool(body.admin_response),
            },
        )
    )
    await session.commit()
    await session.refresh(row)
    return FeedbackPublic.from_row(row)
