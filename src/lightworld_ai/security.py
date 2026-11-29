"""Password hashing (argon2) and JWT issue/verify. No third-party AI SDK involved."""
from __future__ import annotations

import time
from dataclasses import dataclass

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError

_hasher = PasswordHasher()


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    try:
        return _hasher.verify(password_hash, password)
    except VerifyMismatchError:
        return False
    except ValueError:
        return False


@dataclass(frozen=True)
class AuthClaims:
    user_id: str
    tenant_id: str
    role: str
    # DIRECTIVE 006 Task 1: the user's credential epoch at issue time. A
    # credential change (password change or recovery reset) increments the
    # epoch stored on the user row, so every token carrying an older epoch
    # is rejected at the auth dependency - deterministic at ANY precision,
    # unlike timestamp comparisons.
    credentials_epoch: int | None = None
    issued_at: int | None = None


def create_access_token(
    claims: AuthClaims, secret: str, algorithm: str = "HS256", ttl_minutes: int = 60
) -> tuple[str, int]:
    now = int(time.time())
    payload = {
        "sub": claims.user_id,
        "tid": claims.tenant_id,
        "role": claims.role,
        "iat": now,
        "exp": now + ttl_minutes * 60,
    }
    if claims.credentials_epoch is not None:
        payload["ver"] = claims.credentials_epoch
    token = jwt.encode(payload, secret, algorithm=algorithm)
    return token, ttl_minutes * 60


class TokenError(Exception):
    """Raised when a token is invalid, expired or malformed."""


def decode_access_token(token: str, secret: str, algorithm: str = "HS256") -> AuthClaims:
    try:
        payload = jwt.decode(token, secret, algorithms=[algorithm])
    except jwt.PyJWTError as exc:
        raise TokenError(str(exc)) from exc
    if not payload.get("sub") or not payload.get("tid"):
        raise TokenError("token missing subject/tenant claims")
    issued_at_raw = payload.get("iat")
    epoch_raw = payload.get("ver")
    return AuthClaims(
        user_id=str(payload["sub"]),
        tenant_id=str(payload["tid"]),
        role=str(payload.get("role", "member")),
        credentials_epoch=int(epoch_raw) if epoch_raw is not None else None,
        issued_at=int(issued_at_raw) if issued_at_raw is not None else None,
    )
