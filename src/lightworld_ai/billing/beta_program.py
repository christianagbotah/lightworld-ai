"""Controlled-beta program (DIRECTIVE 010 Task 7 - commercial infrastructure).

A controlled beta is CONTROLLED by construction, not by policy prose:

  * Platform administrators mint cohort-scoped invite codes with an
    explicit redemption cap and optional expiry; codes can be revoked.
  * Redemption requires the inviter-side code to be live (not revoked,
    not expired, under its cap) AND the invitee-side acceptance of the
    CURRENT beta terms version - a mismatched or missing terms acceptance
    is refused (fail-closed). The accepted version is pinned per
    participant, so "which terms did this user accept" is always
    answerable.
  * One participation per user (unique constraint); leaving the program
    is recorded, never erased.
  * Every mutation (invite minted/revoked, redeemed, left) is audited.
    Audit details reference the INVITE ID, never the code value itself.

The terms text lives in docs/BETA_TERMS.md; ``BETA_TERMS_VERSION`` below
pins the exact version string users accept.
"""
from __future__ import annotations

import secrets
import uuid
from datetime import UTC, datetime
from typing import TypedDict

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from lightworld_ai.models import AuditEventModel, BetaInviteModel, BetaParticipationModel

BETA_TERMS_VERSION = "beta-terms-2026-11-30-v1"

STATUS_ACTIVE = "active"
STATUS_LEFT = "left"
STATUS_REVOKED = "revoked"


class BetaProgramError(ValueError):
    """A beta-program operation was refused (fail-closed)."""


def _new_invite_code() -> str:
    return f"BETA-{secrets.token_hex(8).upper()}"


async def create_invite(
    session: AsyncSession,
    *,
    cohort: str,
    max_redemptions: int,
    created_by: str,
    expires_at: datetime | None = None,
    notes: str = "",
) -> BetaInviteModel:
    if max_redemptions < 1:
        raise BetaProgramError("max_redemptions must be >= 1")
    invite = BetaInviteModel(
        id=str(uuid.uuid4()),
        code=_new_invite_code(),
        cohort=cohort.strip()[:64],
        max_redemptions=max_redemptions,
        redeemed_count=0,
        expires_at=expires_at,
        notes=notes.strip()[:500],
        created_by=created_by,
    )
    session.add(invite)
    session.add(
        AuditEventModel(
            tenant_id=None,
            actor=created_by,
            action="beta.invite_created",
            detail={
                "invite_id": invite.id,
                "cohort": invite.cohort,
                "max_redemptions": max_redemptions,
                "expires_at": expires_at.isoformat() if expires_at else None,
            },
        )
    )
    await session.commit()
    await session.refresh(invite)
    return invite


async def revoke_invite(
    session: AsyncSession, *, invite_id: str, actor: str
) -> BetaInviteModel:
    invite = (
        await session.execute(
            select(BetaInviteModel).where(BetaInviteModel.id == invite_id)
            .with_for_update().execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if invite is None:
        raise BetaProgramError("invite not found")
    if invite.revoked_at is not None:
        raise BetaProgramError("invite already revoked")
    invite.revoked_at = datetime.now(UTC)
    session.add(
        AuditEventModel(
            tenant_id=None,
            actor=actor,
            action="beta.invite_revoked",
            detail={
                "invite_id": invite.id,
                "redeemed_count": invite.redeemed_count,
            },
        )
    )
    await session.commit()
    await session.refresh(invite)
    return invite


async def revoke_participation(
    session: AsyncSession, *, participation_id: str, actor: str
) -> BetaParticipationModel:
    """DIRECTIVE 011 Task 5: revoke ONE participant's access.

    An invitation's revocation stops FUTURE redemptions; THIS operation is
    the access lever for a user already inside the program: the
    participation moves to ``revoked`` and the application-level beta
    admission gate (billing.beta_access) refuses the user from that
    moment on. Recorded in the audit trail like every mutation.
    """
    participation = (
        await session.execute(
            select(BetaParticipationModel).where(
                BetaParticipationModel.id == participation_id
            )
        )
    ).scalar_one_or_none()
    if participation is None:
        raise BetaProgramError("participation not found")
    if participation.status != STATUS_ACTIVE:
        raise BetaProgramError(
            f"participation is not active (status {participation.status!r})"
        )
    participation.status = STATUS_REVOKED
    participation.revoked_at = datetime.now(UTC)
    session.add(
        AuditEventModel(
            tenant_id=participation.tenant_id,
            actor=actor,
            action="beta.participation_revoked",
            detail={
                "participation_id": participation.id,
                "user_id": participation.user_id,
                "invite_id": participation.invite_id,
            },
        )
    )
    await session.commit()
    await session.refresh(participation)
    return participation


async def redeem_invite(
    session: AsyncSession,
    *,
    user_id: str,
    tenant_id: str,
    actor_email: str,
    code: str,
    accept_terms_version: str,
) -> BetaParticipationModel:
    """Redeem an invite: verify code liveness + EXACT terms acceptance.

    The terms acceptance must equal the CURRENT ``BETA_TERMS_VERSION``
    exactly - an out-of-date acceptance is a refusal naming the required
    version (fail-closed), not a silent upgrade of consent.
    """
    if accept_terms_version != BETA_TERMS_VERSION:
        raise BetaProgramError(
            f"terms acceptance mismatch: this beta requires acceptance of "
            f"'{BETA_TERMS_VERSION}'; got '{accept_terms_version}'"
        )
    invite = (
        await session.execute(
            select(BetaInviteModel).where(BetaInviteModel.code == code.strip())
            .with_for_update().execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if invite is None:
        raise BetaProgramError("invite code not recognized")
    # DIRECTIVE 011 Task 1: the invite row is now LOCKED (above) until the
    # redemption transaction commits, so concurrent redemptions of the
    # SAME code serialize on the row lock and the cap is exact.
    if invite.revoked_at is not None:
        raise BetaProgramError("invite has been revoked")
    expiry = invite.expires_at
    if expiry is not None:
        if expiry.tzinfo is None:
            # SQLite returns naive datetimes; PostgreSQL returns aware ones.
            expiry = expiry.replace(tzinfo=UTC)
        if expiry <= datetime.now(UTC):
            raise BetaProgramError("invite has expired")
    if invite.redeemed_count >= invite.max_redemptions:
        raise BetaProgramError("invite redemption cap reached")

    existing = (
        await session.execute(
            select(BetaParticipationModel).where(
                BetaParticipationModel.user_id == user_id,
                BetaParticipationModel.status == STATUS_ACTIVE,
            )
        )
    ).scalar_one_or_none()
    if existing is not None:
        raise BetaProgramError(
            "user already participates in the controlled beta"
        )

    participation = BetaParticipationModel(
        id=str(uuid.uuid4()),
        user_id=user_id,
        tenant_id=tenant_id,
        invite_id=invite.id,
        cohort=invite.cohort,
        terms_version=accept_terms_version,
        status=STATUS_ACTIVE,
        consented_at=datetime.now(UTC),
    )
    invite.redeemed_count += 1
    session.add(participation)
    session.add(
        AuditEventModel(
            tenant_id=tenant_id,
            actor=actor_email,
            action="beta.redeemed",
            detail={
                "invite_id": invite.id,
                "cohort": invite.cohort,
                "terms_version": accept_terms_version,
                "participation_id": participation.id,
            },
        )
    )
    try:
        await session.commit()
    except IntegrityError as exc:
        # DIRECTIVE 011 Task 1 - CONCURRENT BETA REDEMPTIONS ACROSS
        # MULTIPLE INVITATIONS: two different live codes presented by the
        # same user in parallel both pass the active-participation check
        # above; the unique constraint on beta_participations.user_id
        # elects exactly one redemption and the loser is refused honestly
        # (never silently enrolled twice).
        await session.rollback()
        raise BetaProgramError(
            "user already participates in the controlled beta "
            "(concurrent redemption refused)"
        ) from exc
    await session.refresh(participation)
    return participation


async def leave_program(
    session: AsyncSession, *, user_id: str, actor_email: str, tenant_id: str
) -> BetaParticipationModel:
    participation = (
        await session.execute(
            select(BetaParticipationModel).where(
                BetaParticipationModel.user_id == user_id,
                BetaParticipationModel.status == STATUS_ACTIVE,
            )
        )
    ).scalar_one_or_none()
    if participation is None:
        raise BetaProgramError("user does not participate in the beta")
    participation.status = STATUS_LEFT
    participation.left_at = datetime.now(UTC)
    session.add(
        AuditEventModel(
            tenant_id=tenant_id,
            actor=actor_email,
            action="beta.left",
            detail={"participation_id": participation.id},
        )
    )
    try:
        await session.commit()
    except IntegrityError as exc:  # pragma: no cover - defensive
        await session.rollback()
        raise BetaProgramError(
            "beta participation update refused by a concurrent guard"
        ) from exc
    await session.refresh(participation)
    return participation


async def participation_for_user(
    session: AsyncSession, user_id: str
) -> BetaParticipationModel | None:
    return (
        await session.execute(
            select(BetaParticipationModel)
            .where(BetaParticipationModel.user_id == user_id)
            .order_by(BetaParticipationModel.consented_at.desc())
        )
    ).scalar_one_or_none()


async def list_participants(
    session: AsyncSession,
) -> list[BetaParticipationModel]:
    rows = (
        (
            await session.execute(
                select(BetaParticipationModel).order_by(
                    BetaParticipationModel.consented_at.desc()
                )
            )
        )
        .scalars()
        .all()
    )
    return list(rows)


async def list_invites(session: AsyncSession) -> list[BetaInviteModel]:
    rows = (
        (
            await session.execute(
                select(BetaInviteModel).order_by(
                    BetaInviteModel.created_at.desc()
                )
            )
        )
        .scalars()
        .all()
    )
    return list(rows)


class InvitePublicDict(TypedDict):
    """Typed response contract for one beta invite (admin view)."""

    id: str
    code: str
    cohort: str
    max_redemptions: int
    redeemed_count: int
    expires_at: str | None
    revoked_at: str | None
    notes: str
    created_by: str
    created_at: str


class ParticipationPublicDict(TypedDict):
    """Typed response contract for one beta participation."""

    id: str
    user_id: str
    tenant_id: str
    cohort: str
    terms_version: str
    status: str
    consented_at: str
    left_at: str | None
    revoked_at: str | None


def as_invite_public(invite: BetaInviteModel) -> InvitePublicDict:
    """Admin-facing view (admins mint and manage the codes)."""
    return {
        "id": invite.id,
        "code": invite.code,
        "cohort": invite.cohort,
        "max_redemptions": invite.max_redemptions,
        "redeemed_count": invite.redeemed_count,
        "expires_at": invite.expires_at.isoformat() if invite.expires_at else None,
        "revoked_at": invite.revoked_at.isoformat() if invite.revoked_at else None,
        "notes": invite.notes,
        "created_by": invite.created_by,
        "created_at": invite.created_at.isoformat(),
    }


def as_participation_public(
    participation: BetaParticipationModel,
) -> ParticipationPublicDict:
    left_at = (
        participation.left_at.isoformat() if participation.left_at else None
    )
    revoked_at = participation.revoked_at
    return {
        "id": participation.id,
        "user_id": participation.user_id,
        "tenant_id": participation.tenant_id,
        "cohort": participation.cohort,
        "terms_version": participation.terms_version,
        "status": participation.status,
        "consented_at": participation.consented_at.isoformat(),
        "left_at": left_at,
        "revoked_at": (
            revoked_at.isoformat() if revoked_at is not None else None
        ),
    }
