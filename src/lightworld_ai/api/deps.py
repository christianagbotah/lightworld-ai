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
    """JWT bearer authentication against the authoritative FastAPI backend.

    DIRECTIVE 006 Task 1 (SESSION REVOCATION): access tokens issued before
    the user's most recent credential change are rejected, so a password
    change - direct or through account recovery - immediately revokes every
    previously issued session (the login response is the only way back in).
    """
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
    # DIRECTIVE 006 Task 1 (SESSION REVOCATION): a token is rejected when
    # its credential epoch is older than the user's current epoch - i.e. it
    # was issued before the most recent credential change. Tokens without
    # an epoch claim predate the mechanism and are accepted ONLY while the
    # user has never changed credentials (epoch 0 and no update timestamp).
    user_epoch = int(user.credentials_epoch or 0)
    if claims.credentials_epoch is None:
        if user_epoch > 0 or user.credentials_updated_at is not None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="session revoked: credentials changed; sign in again",
            )
    elif claims.credentials_epoch != user_epoch:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="session revoked: credentials changed; sign in again",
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

    def reset(self) -> None:
        """Clear all counters (test seam and operator reset)."""
        self._hits.clear()


class FailureThrottle:
    """DIRECTIVE 006 Task 1: login and password-recovery abuse prevention.

    A sliding-window failure counter with lockout and exponential backoff:

      * ``record_failure``  - one failed attempt for ``key``; once the
        failure count within ``window_seconds`` reaches ``max_failures`` the
        key is locked for ``lockout_seconds`` (doubling with each lockout
        streak, capped at ``max_lockout_seconds``).
      * ``retry_after``     - seconds remaining in an active lockout (0.0 =
        not locked).
      * ``record_success``  - clears the key (successful authentication).

    Per-process by design (mirroring the documented RateLimiter placeholder);
    a durable shared store is the documented production upgrade path. Used
    on login (per identity AND per source IP) and on recovery requests
    (per IP), so credential stuffing and reset-link enumeration both hit a
    hard, escalating wall instead of free retries.
    """

    def __init__(
        self,
        *,
        max_failures: int = 5,
        window_seconds: float = 300.0,
        lockout_seconds: float = 300.0,
        max_lockout_seconds: float = 3600.0,
    ) -> None:
        self.max_failures = max_failures
        self.window_seconds = window_seconds
        self.lockout_seconds = lockout_seconds
        self.max_lockout_seconds = max_lockout_seconds
        self._failures: dict[str, list[float]] = {}
        self._locked_until: dict[str, float] = {}
        self._lockout_streak: dict[str, int] = {}

    def retry_after(self, key: str) -> float:
        now = time.monotonic()
        until = self._locked_until.get(key, 0.0)
        if until <= now:
            return 0.0
        return until - now

    def record_failure(self, key: str) -> float:
        """Record a failure; return the resulting retry_after (may be 0.0)."""
        now = time.monotonic()
        if self.retry_after(key) > 0.0:
            return self.retry_after(key)
        window_start = now - self.window_seconds
        recent = [t for t in self._failures.get(key, []) if t > window_start]
        recent.append(now)
        self._failures[key] = recent
        if len(recent) >= self.max_failures:
            streak = min(self._lockout_streak.get(key, 0) + 1, 10)
            self._lockout_streak[key] = streak
            lockout = min(
                self.lockout_seconds * (2 ** (streak - 1)),
                self.max_lockout_seconds,
            )
            self._locked_until[key] = now + lockout
            self._failures[key] = []
            return lockout
        return 0.0

    def record_success(self, key: str) -> None:
        self._failures.pop(key, None)
        self._locked_until.pop(key, None)
        self._lockout_streak.pop(key, None)


async def enforce_chat_rate_limit(
    request: Request, user: AuthContext = Depends(get_current_user)
) -> AuthContext:
    # DIRECTIVE 008 Task 7: the limiter backend is async (the distributed
    # backend decides inside a shared-store transaction).
    from lightworld_ai.api.rate_limits import RateLimitBackend

    limiter: RateLimitBackend = request.app.state.rate_limiter
    if not await limiter.allow(user.user_id):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="chat rate limit exceeded; try again shortly",
        )
    return user


def client_ip(request: Request) -> str:
    """Best-effort client IP for abuse-prevention keying (proxy-aware).

    Direct connections use the socket peer; when a proxy chain is present
    the first (client-supplied) X-Forwarded-For entry is used. Unavailable
    peers degrade to the literal ``unknown`` bucket, which still rate-limits
    - it just cannot distinguish sources.
    """
    forwarded = request.headers.get("x-forwarded-for", "")
    if forwarded:
        first = forwarded.split(",", 1)[0].strip()
        if first:
            return first
    if request.client is not None and request.client.host:
        return request.client.host
    return "unknown"
