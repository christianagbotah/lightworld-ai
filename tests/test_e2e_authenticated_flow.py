"""Authenticated end-to-end frontend-to-backend contract test.

Validates that every route and payload shape the Next.js frontend consumes
(src/lib/types.ts, src/lib/api.ts) exists on the authoritative FastAPI backend
and responds with the documented schema. Runs the full user journey:
register -> login -> me -> sessions -> streaming chat -> sources -> delete.
"""
from __future__ import annotations

import json

FRONTEND_CONTRACT_PATHS = {
    "/api/v1/health": {"GET"},
    "/api/v1/ready": {"GET"},
    "/api/v1/auth/register": {"POST"},
    "/api/v1/auth/login": {"POST"},
    "/api/v1/auth/me": {"GET"},
    "/api/v1/sessions": {"GET", "POST"},
    "/api/v1/sessions/{session_id}": {"GET", "DELETE"},
    "/api/v1/chat": {"POST"},
    "/api/v1/sources": {"GET"},
}


class TestFrontendBackendContract:
    async def test_openapi_contains_all_frontend_routes(self, client) -> None:  # type: ignore[no-untyped-def]
        spec = (await client.get("/openapi.json")).json()
        for path, methods in FRONTEND_CONTRACT_PATHS.items():
            assert path in spec["paths"], f"missing route consumed by frontend: {path}"
            for method in methods:
                assert method.lower() in spec["paths"][path], f"{method} missing on {path}"

    async def test_health_payload_shape(self, client) -> None:  # type: ignore[no-untyped-def]
        body = (await client.get("/api/v1/health")).json()
        assert set(body.keys()) == {"status"}
        assert body["status"] == "ok"

    async def test_readiness_payload_shape(self, client) -> None:  # type: ignore[no-untyped-def]
        body = (await client.get("/api/v1/ready")).json()
        assert "checks" in body and "database" in body["checks"]
        assert body["checks"]["database"] == "ok"


class TestAuthenticatedUserJourney:
    async def test_full_journey(self, client) -> None:  # type: ignore[no-untyped-def]
        # 1. register
        reg = await client.post(
            "/api/v1/auth/register",
            json={
                "email": "journey@example.com",
                "password": "Password123!",
                "display_name": "Journey User",
            },
        )
        assert reg.status_code == 201
        user = reg.json()
        assert {"user_id", "tenant_id", "email", "display_name"} <= set(user)

        # 2. login
        login = await client.post(
            "/api/v1/auth/login",
            json={"email": "journey@example.com", "password": "Password123!"},
        )
        assert login.status_code == 200
        token_body = login.json()
        assert {"access_token", "token_type", "expires_in", "user"} <= set(token_body)
        assert token_body["token_type"] == "bearer"
        headers = {"Authorization": f"Bearer {token_body['access_token']}"}

        # 3. me
        me = await client.get("/api/v1/auth/me", headers=headers)
        assert me.status_code == 200 and me.json()["email"] == "journey@example.com"

        # 4. create session
        session = await client.post(
            "/api/v1/sessions", json={"title": "My Ghana questions"}, headers=headers
        )
        assert session.status_code == 201
        session_id = session.json()["session_id"]

        # 5. streaming chat with citations
        collected = ""
        citations = []
        done_frame = None
        async with client.stream(
            "POST",
            "/api/v1/chat",
            json={"session_id": session_id, "message": "fixture about cocoa throughput"},
            headers=headers,
        ) as response:
            assert response.status_code == 200
            buffer = ""
            async for chunk in response.aiter_bytes():
                buffer += chunk.decode("utf-8")
                while "\n\n" in buffer:
                    frame, buffer = buffer.split("\n\n", 1)
                    name, data = "", ""
                    for line in frame.split("\n"):
                        if line.startswith("event: "):
                            name = line.removeprefix("event: ").strip()
                        if line.startswith("data: "):
                            data = line.removeprefix("data: ")
                    if not name:
                        continue
                    payload = json.loads(data) if data else {}
                    if name == "delta":
                        collected += payload["content"]
                    elif name == "citation":
                        citations.append(payload)
                    elif name == "done":
                        done_frame = payload
                    elif name == "error":
                        raise AssertionError(f"unexpected error frame: {payload}")
        assert done_frame and done_frame["grounded"] is True
        assert citations and citations[0]["synthetic"] is True
        assert collected.strip()
        assert done_frame["citations"][0]["index"] >= 1

        # 6. session history persists both messages
        detail = (
            await client.get(f"/api/v1/sessions/{session_id}", headers=headers)
        ).json()
        assert [m["role"] for m in detail["messages"]] == ["user", "assistant"]

        # 7. sources panel data
        sources = (await client.get("/api/v1/sources", headers=headers)).json()
        assert any(s["synthetic"] for s in sources)

        # 8. delete session
        assert (
            await client.delete(f"/api/v1/sessions/{session_id}", headers=headers)
        ).status_code == 204

    async def test_second_tenant_cannot_read_first_tenant_history(self, client) -> None:  # type: ignore[no-untyped-def]
        from tests.conftest import register_and_login

        first = await register_and_login(client, "tenant-a@example.com")
        session_id = (
            await client.post("/api/v1/sessions", json={}, headers=first)
        ).json()["session_id"]
        second = await register_and_login(client, "tenant-b@example.com")
        assert (
            await client.get(f"/api/v1/sessions/{session_id}", headers=second)
        ).status_code == 404
