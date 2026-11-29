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
    return AuthClaims(
        user_id=str(payload["sub"]),
        tenant_id=str(payload["tid"]),
        role=str(payload.get("role", "member")),
    )
