"""Account recovery (DIRECTIVE 005 Task 5).

One-shot, expiring, hash-stored password reset tokens:

  * ``request_reset`` - always returns the SAME generic response whether or
    not the email exists (no account enumeration). When the account exists,
    a single-use token (uuid + secrets) is stored as sha256 and the reset
    link is handed to the mailer abstraction. The development mailer logs
    the link (and records it in a capture for tests); a real SMTP mailer is
    a deployment concern behind the same interface.
  * ``consume_reset`` - verifies the token (hash lookup, unexpired, unused),
    applies the password change in the SAME transaction as marking the
    token used, and audits the event. Tokens are one-shot; re-use fails.
"""
from __future__ import annotations

import hashlib
import secrets
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from lightworld_ai.models import (
    AuditEventModel,
    PasswordResetTokenModel,
    UserModel,
    utcnow,
)

RESET_TTL_MINUTES = 30


@dataclass(frozen=True)
class ResetRequestOutcome:
    email: str
    token: str | None  # None => account not found (generic path)
    link: str | None


class DevMailer:
    """Development/test mailer: logs the link and captures it for tests.

    Retained for backwards compatibility with existing tests; new code
    should use lightworld_ai.mailer.ConsoleMailer instead.
    """

    def __init__(self) -> None:
        self.sent: list[str] = []

    def send_reset_link(self, email: str, link: str) -> None:
        self.sent.append(link)
        # Logging the link is the documented development behaviour; in a real
        # deployment an SMTP/transactional mailer sends it instead.
        print(f"[dev-mailer] password reset link for {email}: {link}")


_MAILER = DevMailer()


def set_mailer(mailer: DevMailer) -> DevMailer:
    """Test seam: install a fresh mailer and return it."""
    global _MAILER
    _MAILER = mailer
    return _MAILER


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def build_reset_link(token: str) -> str:
    return f"/reset-password?token={token}"


async def request_reset(
    session: AsyncSession, email: str, *, base_path: str = "/reset-password"
) -> ResetRequestOutcome:
    """Create a one-shot reset token for the account (if it exists)."""
    normalized = email.strip().lower()
    user = (
        await session.execute(select(UserModel).where(UserModel.email == normalized))
    ).scalar_one_or_none()
    if user is None:
        return ResetRequestOutcome(email=normalized, token=None, link=None)

    token = secrets.token_urlsafe(32)
    session.add(
        PasswordResetTokenModel(
            id=str(uuid.uuid4()),
            user_id=user.id,
            token_hash=_hash_token(token),
            expires_at=datetime.now(UTC) + timedelta(minutes=RESET_TTL_MINUTES),
        )
    )
    link = f"{base_path}?token={token}"
    _MAILER.send_reset_link(normalized, link)
    await session.flush()
    return ResetRequestOutcome(email=normalized, token=token, link=link)


async def consume_reset(
    session: AsyncSession, token: str, new_password: str
) -> tuple[bool, str]:
    """Verify the token and apply the password change atomically.

    Returns (ok, reason). The token's used_at is set in the same transaction
    as the password change; a failure rolls both back.
    """
    row = (
        await session.execute(
            select(PasswordResetTokenModel).where(
                PasswordResetTokenModel.token_hash == _hash_token(token)
            ).with_for_update()
        )
    ).scalar_one_or_none()
    if row is None:
        return False, "reset token not recognized"
    if row.used_at is not None:
        return False, "reset token already used"
    expires = row.expires_at
    if expires.tzinfo is None:
        expires = expires.replace(tzinfo=UTC)
    if datetime.now(UTC) > expires:
        return False, "reset token expired"

    from lightworld_ai.security import hash_password

    user = await session.get(UserModel, row.user_id)
    if user is None:
        return False, "account no longer exists"
    user.password_hash = hash_password(new_password)
    # DIRECTIVE 006 Task 1: recovery-driven password changes also revoke
    # every previously issued session (credential-epoch revocation at the
    # auth dependency), and all other outstanding reset tokens are
    # invalidated for the account so a leak of one token cannot reset twice.
    user.credentials_updated_at = utcnow()
    user.credentials_epoch = int(user.credentials_epoch or 0) + 1
    stale = (
        await session.execute(
            select(PasswordResetTokenModel).where(
                PasswordResetTokenModel.user_id == user.id,
                PasswordResetTokenModel.used_at.is_(None),
            )
        )
    ).scalars()
    now = datetime.now(UTC)
    for other in stale:
        other.used_at = now
    row.used_at = now
    session.add(
        AuditEventModel(
            tenant_id=user.tenant_id,
            actor="account-recovery",
            action="auth.password_reset",
            detail={"user_id": user.id},
        )
    )
    await session.flush()
    return True, ""
