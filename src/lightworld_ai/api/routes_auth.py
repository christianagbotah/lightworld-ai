"""Authentication endpoints: register (creates tenant+owner user) and login."""
from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from lightworld_ai.api.deps import AuthContext, get_current_user, get_db
from lightworld_ai.api.schemas import (
    LoginRequest,
    RegisterRequest,
    TokenResponse,
    UserPublic,
)
from lightworld_ai.models import AuditEventModel, TenantModel, UserModel
from lightworld_ai.recovery import consume_reset, request_reset
from lightworld_ai.roles import ROLE_OWNER, assert_assignable_role
from lightworld_ai.security import (
    AuthClaims,
    create_access_token,
    hash_password,
    verify_password,
)

router = APIRouter(prefix="/auth", tags=["auth"])


def _user_public(user: UserModel) -> UserPublic:
    return UserPublic(
        user_id=user.id,
        tenant_id=user.tenant_id,
        email=user.email,
        display_name=user.display_name,
        role=user.role,
    )


@router.post("/register", response_model=UserPublic, status_code=status.HTTP_201_CREATED)
async def register(body: RegisterRequest, session: AsyncSession = Depends(get_db)) -> UserPublic:
    existing = await session.execute(
        select(UserModel).where(UserModel.email == body.email)
    )
    if existing.scalar_one_or_none() is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="email already registered"
        )
    tenant = TenantModel(
        id=str(uuid.uuid4()), name=f"{body.display_name}'s workspace"
    )
    session.add(tenant)
    await session.flush()
    # P0-A correction: public registration creates exactly one TENANT-SCOPE
    # owner of a brand-new tenant. It can never grant platform administration
    # privileges; assert_assignable_role enforces this invariant even if the
    # constant above were ever changed carelessly.
    registration_role = ROLE_OWNER
    assert_assignable_role(registration_role)
    user = UserModel(
        id=str(uuid.uuid4()),
        tenant_id=tenant.id,
        email=body.email,
        password_hash=hash_password(body.password),
        display_name=body.display_name,
        role=registration_role,
    )
    session.add(user)
    session.add(
        AuditEventModel(
            tenant_id=tenant.id,
            actor=body.email,
            action="user.registered",
            detail={"tenant_id": tenant.id},
        )
    )
    await session.flush()
    return _user_public(user)


@router.post("/login", response_model=TokenResponse)
async def login(
    body: LoginRequest, request: Request, session: AsyncSession = Depends(get_db)
) -> TokenResponse:
    result = await session.execute(select(UserModel).where(UserModel.email == body.email))
    user = result.scalar_one_or_none()
    if user is None or not verify_password(user.password_hash, body.password):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="invalid credentials"
        ) from None
    settings = request.app.state.settings
    token, expires_in = create_access_token(
        AuthClaims(user_id=user.id, tenant_id=user.tenant_id, role=user.role),
        secret=settings.jwt_secret,
        algorithm=settings.jwt_algorithm,
        ttl_minutes=settings.jwt_ttl_minutes,
    )
    return TokenResponse(
        access_token=token,
        token_type="bearer",  # noqa: S106 - constant identifier, not a secret
        expires_in=expires_in,
        user=_user_public(user),
    )


@router.get("/me", response_model=UserPublic)
async def me(user: AuthContext = Depends(get_current_user)) -> UserPublic:
    return UserPublic(
        user_id=user.user_id,
        tenant_id=user.tenant_id,
        email=user.email,
        display_name=user.display_name,
        role=user.role,
    )


class ProfileUpdateRequest(BaseModel):
    display_name: str = Field(min_length=1, max_length=255)


class PasswordChangeRequest(BaseModel):
    current_password: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=10, max_length=128)


class RecoveryRequestRequest(BaseModel):
    email: EmailStr


class RecoveryResetRequest(BaseModel):
    token: str = Field(min_length=16, max_length=128)
    new_password: str = Field(min_length=10, max_length=128)


@router.patch("/me", response_model=UserPublic)
async def update_profile(
    body: ProfileUpdateRequest,
    user: AuthContext = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> UserPublic:
    """DIRECTIVE 005 Task 5: profile management (display name)."""
    row = await session.get(UserModel, user.user_id)
    if row is None:  # pragma: no cover - token implies existence
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="user not found")
    row.display_name = body.display_name
    session.add(
        AuditEventModel(
            tenant_id=user.tenant_id,
            actor=user.email,
            action="user.profile_updated",
            detail={"user_id": user.user_id},
        )
    )
    await session.commit()
    return _user_public(row)


@router.post("/me/password")
async def change_password(
    body: PasswordChangeRequest,
    user: AuthContext = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    """DIRECTIVE 005 Task 5: password change with current-password re-auth."""
    row = await session.get(UserModel, user.user_id)
    if row is None:  # pragma: no cover - token implies existence
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="user not found")
    if not verify_password(row.password_hash, body.current_password):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN, detail="current password is incorrect"
        )
    row.password_hash = hash_password(body.new_password)
    session.add(
        AuditEventModel(
            tenant_id=user.tenant_id,
            actor=user.email,
            action="user.password_changed",
            detail={"user_id": user.user_id},
        )
    )
    await session.commit()
    return {"status": "changed"}


@router.post("/recovery/request")
async def request_recovery(
    body: RecoveryRequestRequest, request: Request, session: AsyncSession = Depends(get_db)
) -> dict[str, object]:
    """DIRECTIVE 005 Task 5: request a password reset link.

    The response is IDENTICAL whether or not the account exists (no account
    enumeration). When it exists, a one-shot expiring token is stored
    (hash-only) and the reset link goes through the mailer abstraction (the
    development mailer logs it; an SMTP mailer is a deployment concern).
    """
    if request.app.state.settings.environment != "dev":
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Account recovery is not available until secure email delivery is configured.",
        )
    await request_reset(session, body.email)
    await session.commit()
    return {
        "status": "requested",
        "detail": (
            "If an account exists for that email, a password reset link has "
            "been sent. The link expires in 30 minutes and can be used once."
        ),
    }


@router.post("/recovery/reset")
async def reset_password(
    body: RecoveryResetRequest, request: Request, session: AsyncSession = Depends(get_db)
) -> dict[str, object]:
    """DIRECTIVE 005 Task 5: consume a reset token and set a new password."""
    if request.app.state.settings.environment != "dev":
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Account recovery is not available until secure email delivery is configured.",
        )
    ok, reason = await consume_reset(session, body.token, body.new_password)
    if not ok:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, detail=reason or "reset failed"
        )
    await session.commit()
    return {"status": "changed"}
