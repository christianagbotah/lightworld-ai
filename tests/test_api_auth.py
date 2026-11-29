"""Authentication API: register, login, me, failure modes."""
from __future__ import annotations

from tests.conftest import register_and_login


class TestAuthApi:
    async def test_register_login_me_roundtrip(self, client) -> None:  # type: ignore[no-untyped-def]
        headers = await register_and_login(client, "auth@example.com")
        me = await client.get("/api/v1/auth/me", headers=headers)
        assert me.status_code == 200
        body = me.json()
        assert body["email"] == "auth@example.com"
        assert body["role"] == "owner"
        assert body["tenant_id"]

    async def test_register_duplicate_email_conflict(self, client) -> None:  # type: ignore[no-untyped-def]
        first = await client.post(
            "/api/v1/auth/register",
            json={"email": "dup@example.com", "password": "Password123!", "display_name": "A"},
        )
        assert first.status_code == 201
        second = await client.post(
            "/api/v1/auth/register",
            json={"email": "dup@example.com", "password": "Password123!", "display_name": "B"},
        )
        assert second.status_code == 409

    async def test_short_password_rejected(self, client) -> None:  # type: ignore[no-untyped-def]
        resp = await client.post(
            "/api/v1/auth/register",
            json={"email": "short@example.com", "password": "short", "display_name": "A"},
        )
        assert resp.status_code == 422

    async def test_login_wrong_password(self, client) -> None:  # type: ignore[no-untyped-def]
        await client.post(
            "/api/v1/auth/register",
            json={"email": "pw@example.com", "password": "Password123!", "display_name": "A"},
        )
        resp = await client.post(
            "/api/v1/auth/login", json={"email": "pw@example.com", "password": "WrongPassword1"}
        )
        assert resp.status_code == 401
        assert "request_id" in resp.json()

    async def test_protected_route_requires_token(self, client) -> None:  # type: ignore[no-untyped-def]
        resp = await client.get("/api/v1/sessions")
        assert resp.status_code == 401

    async def test_invalid_token_rejected(self, client) -> None:  # type: ignore[no-untyped-def]
        resp = await client.get(
            "/api/v1/auth/me", headers={"Authorization": "Bearer not-a-jwt"}
        )
        assert resp.status_code == 401

    async def test_error_envelope_contains_request_id(self, client) -> None:  # type: ignore[no-untyped-def]
        resp = await client.get("/api/v1/sessions")
        body = resp.json()
        assert set(body.keys()) >= {"detail", "request_id"}
        assert len(body["request_id"]) >= 8
