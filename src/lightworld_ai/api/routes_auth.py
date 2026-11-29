"""Authentication endpoints: register (creates tenant+owner user) and login."""
from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, Request, status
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
