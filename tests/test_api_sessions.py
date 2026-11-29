"""Sessions CRUD API with tenant isolation."""
from __future__ import annotations

from tests.conftest import register_and_login


class TestSessionsApi:
    async def test_create_list_get_delete(self, client, auth_headers) -> None:  # type: ignore[no-untyped-def]
        created = await client.post(
            "/api/v1/sessions", json={"title": "Cocoa questions"}, headers=auth_headers
        )
        assert created.status_code == 201
        session_id = created.json()["session_id"]

        listed = await client.get("/api/v1/sessions", headers=auth_headers)
        assert listed.status_code == 200
        assert [s["session_id"] for s in listed.json()] == [session_id]
        assert listed.json()[0]["title"] == "Cocoa questions"

        detail = await client.get(f"/api/v1/sessions/{session_id}", headers=auth_headers)
        assert detail.status_code == 200
        assert detail.json()["messages"] == []

        deleted = await client.delete(f"/api/v1/sessions/{session_id}", headers=auth_headers)
        assert deleted.status_code == 204
        resp = await client.get(f"/api/v1/sessions/{session_id}", headers=auth_headers)
        assert resp.status_code == 404

    async def test_unknown_session_404(self, client, auth_headers) -> None:  # type: ignore[no-untyped-def]
        resp = await client.get("/api/v1/sessions/missing-id", headers=auth_headers)
        assert resp.status_code == 404

    async def test_tenant_isolation_sessions(self, client, auth_headers) -> None:  # type: ignore[no-untyped-def]
        created = await client.post("/api/v1/sessions", json={}, headers=auth_headers)
        session_id = created.json()["session_id"]

        other_headers = await register_and_login(client, "other-tenant@example.com")
        other_list = await client.get("/api/v1/sessions", headers=other_headers)
        assert session_id not in [s["session_id"] for s in other_list.json()]
        other_detail = await client.get(
            f"/api/v1/sessions/{session_id}", headers=other_headers
        )
        assert other_detail.status_code == 404

    async def test_session_delete_requires_auth(self, client) -> None:  # type: ignore[no-untyped-def]
        resp = await client.delete("/api/v1/sessions/anything")
        assert resp.status_code == 401
