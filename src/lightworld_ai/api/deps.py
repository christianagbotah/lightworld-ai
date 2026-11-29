"""FastAPI dependencies: DB session, authentication, tenancy, rate limiting."""
from __future__ import annotations

import time
from collections.abc import AsyncIterator
from dataclasses import dataclass, field

from fastapi import Depends, HTTPException, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from lightworld_ai.db import session_iterator
from lightworld_ai.models import UserModel
from lightworld_ai.roles import is_platform_admin, is_tenant_admin
from lightworld_ai.security import AuthClaims, TokenError, decode_access_token


@dataclass
class AuthContext:
    user_id: str
    tenant_id: str
    email: str
    display_name: str
    role: str


async def get_db(request: Request) -> AsyncIterator[AsyncSession]:
    factory = request.app.state.session_factory
    async for session in session_iterator(factory):
        yield session


async def get_current_user(
    request: Request, session: AsyncSession = Depends(get_db)
) -> AuthContext:
    """JWT bearer authentication against the authoritative FastAPI backend."""
    auth_header = request.headers.get("Authorization", "")
    if not auth_header.startswith("Bearer "):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="missing bearer token",
        )
    token = auth_header.removeprefix("Bearer ").strip()
    settings = request.app.state.settings
    try:
        claims: AuthClaims = decode_access_token(
            token, settings.jwt_secret, settings.jwt_algorithm
        )
    except TokenError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail=f"invalid token: {exc}"
        ) from exc

    user = await session.get(UserModel, claims.user_id)
    if user is None or user.tenant_id != claims.tenant_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="user not found for token"
        )
    return AuthContext(
        user_id=user.id,
        tenant_id=user.tenant_id,
        email=user.email,
        display_name=user.display_name,
        role=user.role,
    )


async def require_platform_admin(
    user: AuthContext = Depends(get_current_user),
) -> AuthContext:
    """Guard for GLOBAL platform records (source approval, research,
    global audit). Only Lightworld platform personnel pass; tenant owners and
    ordinary members are rejected (P0-A correction)."""
    if not is_platform_admin(user.role):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="platform administrator privileges required",
        )
    return user


async def require_tenant_admin(
    user: AuthContext = Depends(get_current_user),
) -> AuthContext:
    """Guard for tenant-scoped administrative records. The caller may only
    reach rows of their OWN tenant; every tenant-scoped query must still
    filter on ``user.tenant_id`` (defence in depth)."""
    if not is_tenant_admin(user.role):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="tenant administrator privileges required",
        )
    return user


@dataclass
class RateLimiter:
    """In-memory sliding-window limiter. Per-process only; documented in the
    threat model as the P0 placeholder for a durable quota service."""

    limit: int
    window_seconds: float = 60.0
    _hits: dict[str, list[float]] = field(default_factory=dict)

    def allow(self, key: str) -> bool:
        now = time.monotonic()
        window_start = now - self.window_seconds
        recent = [t for t in self._hits.get(key, []) if t > window_start]
        if len(recent) >= self.limit:
            self._hits[key] = recent
            return False
        recent.append(now)
        self._hits[key] = recent
        return True


async def enforce_chat_rate_limit(
    request: Request, user: AuthContext = Depends(get_current_user)
) -> AuthContext:
    limiter: RateLimiter = request.app.state.rate_limiter
    if not limiter.allow(user.user_id):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="chat rate limit exceeded; try again shortly",
        )
    return user
