"""Application-level controlled-beta access enforcement (DIRECTIVE 011 Task 5).

An invitation, a redemption and a consent record are FORMS - they never
equal access control. This module is the actual APPLICATION-LEVEL gate:

* When enforcement is ENABLED (``LIGHTWORLD_BETA_ACCESS_ENFORCEMENT=
  enforced``), every authenticated ``/api/v1`` request - except health/
  readiness, login, and the beta self-service endpoints - is admitted
  ONLY for an ACTIVE controlled-beta participation. The same gate answers
  direct API calls and any client navigating the application directly:
  there is no path into the product that does not pass through it.
* Verdicts are explicit and honest: ``not-invited`` (no participation),
  ``active`` (admitted), ``left`` (the user left), ``revoked`` (an
  administrator revoked the participation) - and the 403 body says which.
* Platform administrators are admitted without a participation (they
  administer the program); their privileged routes remain gated by the
  role checks that already exist.
* Registration during an enforced beta is INVITATION-ONLY: the register
  endpoint requires a live invite code (validated, not consumed - the
  consented redemption happens afterwards through the normal flow).
* Enforcement is OFF by default and must be turned on explicitly (the
  shared-VPS deployment restriction in deploy/beta/README.md still binds:
  this module makes the gate real; it does NOT authorize deployment).
"""
from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime

from fastapi import Request
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from lightworld_ai.billing import beta_program
from lightworld_ai.config import Settings
from lightworld_ai.models import BetaInviteModel, UserModel
from lightworld_ai.roles import is_platform_admin
from lightworld_ai.security import AuthClaims, TokenError, decode_access_token

ENFORCEMENT_OFF = "off"
ENFORCEMENT_ENFORCED = "enforced"

# Requests admitted WITHOUT an active beta participation: the health and
# readiness probes (proxy/monitor), login (authentication precedes the
# gate), and the beta self-service surface (redeem/status/leave are the
# ONLY ways a user can establish or inspect their admission state).
GATE_EXEMPT_PREFIXES: tuple[str, ...] = (
    "/api/v1/health",
    "/api/v1/ready",
    "/api/v1/auth/login",
    "/api/v1/commercial/beta",
)

STATE_NOT_INVITED = "not-invited"
STATE_ACTIVE = "active"
STATE_LEFT = "left"
STATE_REVOKED = "revoked"
STATE_PLATFORM_ADMIN = "platform-admin"


@dataclass(frozen=True)
class BetaAccessVerdict:
    """One admission decision, with its honest reason."""

    allowed: bool
    state: str
    reason: str

    def to_payload(self) -> dict[str, object]:
        return {
            "code": "beta_access_required",
            "participation_state": self.state,
            "detail": self.reason,
        }


async def beta_access_verdict(
    session: AsyncSession, user: UserModel
) -> BetaAccessVerdict:
    """The genuine admission decision for one authenticated user."""
    if is_platform_admin(user.role):
        return BetaAccessVerdict(
            allowed=True,
            state=STATE_PLATFORM_ADMIN,
            reason="platform administrators administer the beta program",
        )
    participation = await beta_program.participation_for_user(session, user.id)
    if participation is None:
        return BetaAccessVerdict(
            allowed=False,
            state=STATE_NOT_INVITED,
            reason=(
                "no active controlled-beta participation; registration "
                "and access during the controlled beta are invitation-only"
            ),
        )
    if participation.status == beta_program.STATUS_ACTIVE:
        return BetaAccessVerdict(
            allowed=True,
            state=STATE_ACTIVE,
            reason="active controlled-beta participation",
        )
    if participation.status == beta_program.STATUS_LEFT:
        return BetaAccessVerdict(
            allowed=False,
            state=STATE_LEFT,
            reason="the user has left the controlled beta program",
        )
    if participation.status == beta_program.STATUS_REVOKED:
        return BetaAccessVerdict(
            allowed=False,
            state=STATE_REVOKED,
            reason="the controlled-beta participation was revoked",
        )
    return BetaAccessVerdict(
        allowed=False,
        state=str(participation.status),
        reason=f"participation status {participation.status!r} is not active",
    )


async def invite_code_is_live(
    session: AsyncSession, code: str
) -> tuple[bool, str]:
    """Registration-time invitation check (does NOT consume the invite).

    Returns (live, reason). A code is live when it exists, has not been
    revoked, has not expired and is under its redemption cap. The actual
    consented redemption still goes through ``redeem_invite`` after login
    - validating at registration only proves an invitation was presented.
    """
    invite = (
        await session.execute(
            select(BetaInviteModel).where(BetaInviteModel.code == code.strip())
        )
    ).scalar_one_or_none()
    if invite is None:
        return False, "beta invitation code not recognized"
    if invite.revoked_at is not None:
        return False, "beta invitation code has been revoked"
    expiry = invite.expires_at
    if expiry is not None:
        if expiry.tzinfo is None:
            expiry = expiry.replace(tzinfo=UTC)
        if expiry <= datetime.now(UTC):
            return False, "beta invitation code has expired"
    if invite.redeemed_count >= invite.max_redemptions:
        return False, "beta invitation redemption cap reached"
    return True, "live invitation code"


def beta_access_dispatch(
    settings: Settings, session_factory: async_sessionmaker
) -> Callable[[Request, Callable], Awaitable]:
    """Build the HTTP dispatch that enforces admission on every request.

    Mounted by ``create_app`` ONLY when
    ``settings.beta_access_enforcement == "enforced"``. Unauthenticated
    requests pass through untouched - the per-route auth dependencies
    still answer 401. Authenticated requests are admitted only with an
    active participation (platform admins exempt).
    """

    async def _dispatch(request: Request, call_next: Callable) -> object:
        path = request.url.path
        if not path.startswith("/api/v1") or any(
            path.startswith(prefix) for prefix in GATE_EXEMPT_PREFIXES
        ):
            return await call_next(request)
        auth_header = request.headers.get("authorization", "")
        if not auth_header.startswith("Bearer "):
            return await call_next(request)
        token = auth_header.removeprefix("Bearer ").strip()
        try:
            claims: AuthClaims = decode_access_token(
                token, settings.jwt_secret, settings.jwt_algorithm
            )
        except TokenError:
            # Invalid/expired tokens are the route's 401 problem, never a
            # beta question - pass through untouched.
            return await call_next(request)
        session = session_factory()
        try:
            user = await session.get(UserModel, claims.user_id)
            if user is None:
                # Unknown user: the route's own auth check answers 401.
                return await call_next(request)
            verdict = await beta_access_verdict(session, user)
        finally:
            await session.close()
        if verdict.allowed:
            return await call_next(request)
        return JSONResponse(status_code=403, content=verdict.to_payload())

    return _dispatch


__all__ = [
    "ENFORCEMENT_ENFORCED",
    "ENFORCEMENT_OFF",
    "GATE_EXEMPT_PREFIXES",
    "STATE_ACTIVE",
    "STATE_LEFT",
    "STATE_NOT_INVITED",
    "STATE_PLATFORM_ADMIN",
    "STATE_REVOKED",
    "BetaAccessVerdict",
    "beta_access_dispatch",
    "beta_access_verdict",
    "invite_code_is_live",
]
