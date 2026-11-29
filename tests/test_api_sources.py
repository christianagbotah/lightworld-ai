"""Sources API + admin approval workflow (P1-002) + audit trail.

P0-A coverage: global source approval is platform-admin only; tenant owners
and ordinary members are rejected; reviewer identity is derived from the
authenticated principal, never from the request body.
"""
from __future__ import annotations


class TestSourcesApi:
    async def test_list_sources_requires_auth(self, client) -> None:  # type: ignore[no-untyped-def]
        resp = await client.get("/api/v1/sources")
        assert resp.status_code == 401

    async def test_synthetic_fixtures_listed_and_flagged(
                                                       self, client, auth_headers) -> None:  # type: ignore[no-untyped-def]
        resp = await client.get("/api/v1/sources", headers=auth_headers)
        assert resp.status_code == 200
        rows = resp.json()
        assert rows, "fixtures must be seeded"
        for row in rows:
            assert row["synthetic"] is True
            assert "SYNTHETIC" in row["title"] or "synthetic" in row["title"].lower()
            assert row["approved_uses"] == ["retrieval"]
            assert row["status"] == "approved"


class TestAdminWorkflow:
    async def test_register_and_approve_source(
                                             self, client, platform_admin_headers) -> None:  # type: ignore[no-untyped-def]
        reg = await client.post(
            "/api/v1/admin/sources",
            json={
                "source_id": "gss-gh-001",
                "title": "Ghana Statistical Service - candidate",
                "publisher": "Ghana Statistical Service",
                "url": "https://statsghana.gov.gh/",
                "license_reference": "to be reviewed",
                "proposed_uses": ["retrieval", "training"],
            },
            headers=platform_admin_headers,
        )
        assert reg.status_code == 201, reg.text
        assert reg.json()["status"] == "pending"
        assert reg.json()["approved_uses"] == []

        decision = await client.post(
            "/api/v1/admin/sources/gss-gh-001/decision",
            json={"decision": "approve", "approved_uses": ["retrieval"]},
            headers=platform_admin_headers,
        )
        assert decision.status_code == 200
        body = decision.json()
        assert body["status"] == "approved"
        assert body["approved_uses"] == ["retrieval"]
        # Reviewer identity is the authenticated platform-admin principal.
        assert body["reviewer"] == "platform-admin@example.com"

    async def test_reviewer_identity_derived_from_principal(  # type: ignore[no-untyped-def]
        self, client, platform_admin_headers
    ) -> None:
        """Request-body reviewer injection attempts are ignored entirely."""
        await client.post(
            "/api/v1/admin/sources",
            json={
                "source_id": "inject-001",
                "title": "Reviewer injection candidate",
                "publisher": "Someone",
                "url": "https://example.com/",
                "license_reference": "permissive licence",
                "proposed_uses": ["retrieval"],
            },
            headers=platform_admin_headers,
        )
        decision = await client.post(
            "/api/v1/admin/sources/inject-001/decision",
            json={
                "decision": "approve",
                "approved_uses": ["retrieval"],
                "reviewer": "Mx. Forged Reviewer <attacker@example.net>",
            },
            headers=platform_admin_headers,
        )
        assert decision.status_code == 200
        assert decision.json()["reviewer"] == "platform-admin@example.com"

    async def test_deny_flow(
                           self, client, platform_admin_headers) -> None:  # type: ignore[no-untyped-def]
        await client.post(
            "/api/v1/admin/sources",
            json={
                "source_id": "deny-001",
                "title": "Denied candidate",
                "publisher": "Someone",
                "url": "https://example.com/",
                "license_reference": "restrictive license",
                "proposed_uses": ["training"],
            },
            headers=platform_admin_headers,
        )
        decision = await client.post(
            "/api/v1/admin/sources/deny-001/decision",
            json={"decision": "deny", "approved_uses": []},
            headers=platform_admin_headers,
        )
        assert decision.status_code == 200
        assert decision.json()["status"] == "denied"

    async def test_unknown_uses_rejected(
                                       self, client, platform_admin_headers) -> None:  # type: ignore[no-untyped-def]
        resp = await client.post(
            "/api/v1/admin/sources",
            json={
                "source_id": "bad-001",
                "title": "Bad candidate",
                "publisher": "Someone",
                "url": "https://example.com/",
                "license_reference": "unknown",
                "proposed_uses": ["invention"],
            },
            headers=platform_admin_headers,
        )
        assert resp.status_code == 400

    async def test_admin_audit_records_workflow(
                                              self, client, platform_admin_headers) -> None:  # type: ignore[no-untyped-def]
        audit = await client.get("/api/v1/admin/audit", headers=platform_admin_headers)
        assert audit.status_code == 200
        actions = [row["action"] for row in audit.json()]
        assert "source.registered" in actions or "user.registered" in actions


class TestAdminAuthorizationBoundaries:
    """P0-A: tenant owners and ordinary members can never reach global admin."""

    async def test_anonymous_rejected(self, client) -> None:  # type: ignore[no-untyped-def]
        resp = await client.get("/api/v1/admin/audit")
        assert resp.status_code == 401

    async def test_tenant_owner_cannot_use_global_admin(
                                                      self, client, auth_headers) -> None:  # type: ignore[no-untyped-def]
        """auth_headers is a tenant owner (registered): global admin is 403."""
        for path in (
            "/api/v1/admin/sources",
            "/api/v1/admin/audit",
        ):
            resp = await client.get(path, headers=auth_headers)
            assert resp.status_code == 403, (path, resp.status_code)
        resp = await client.post(
            "/api/v1/admin/sources",
            json={
                "source_id": "forbidden-001",
                "title": "Forbidden candidate",
                "publisher": "Someone",
                "url": "https://example.com/",
                "license_reference": "license",
                "proposed_uses": ["retrieval"],
            },
            headers=auth_headers,
        )
        assert resp.status_code == 403

    async def test_tenant_owner_cannot_decide_or_seed(
                                                    self, client, auth_headers) -> None:  # type: ignore[no-untyped-def]
        decision = await client.post(
            "/api/v1/admin/sources/synth-gh-econ-001/decision",
            json={"decision": "approve", "approved_uses": ["retrieval"]},
            headers=auth_headers,
        )
        assert decision.status_code == 403
        seed = await client.post("/api/v1/admin/fixtures/seed", headers=auth_headers)
        assert seed.status_code == 403

    async def test_platform_admin_allowed_on_global_admin(  # type: ignore[no-untyped-def]
        self, client, platform_admin_headers
    ) -> None:
        resp = await client.get("/api/v1/admin/sources", headers=platform_admin_headers)
        assert resp.status_code == 200

    async def test_tenant_scoped_admin_allows_owner(
                                                  self, client, auth_headers) -> None:  # type: ignore[no-untyped-def]
        """Tenant owners administer their OWN tenant records."""
        users = await client.get("/api/v1/admin/tenant/users", headers=auth_headers)
        assert users.status_code == 200
        rows = users.json()
        assert [u["email"] for u in rows] == ["user1@example.com"]
        assert rows[0]["role"] == "owner"

        audit = await client.get("/api/v1/admin/tenant/audit", headers=auth_headers)
        assert audit.status_code == 200
        for row in audit.json():
            assert row["actor"] == "user1@example.com"

    async def test_member_cannot_use_tenant_admin(self, client, app) -> None:  # type: ignore[no-untyped-def]:
        from sqlalchemy import select
        from tests.conftest import register_and_login

        from lightworld_ai.models import UserModel

        headers = await register_and_login(client, "member-user@example.com")
        factory = app.state.session_factory
        async with factory() as session:
            result = await session.execute(
                select(UserModel).where(UserModel.email == "member-user@example.com")
            )
            user = result.scalar_one()
            user.role = "member"
            session.add(user)
            await session.commit()
        resp = await client.get("/api/v1/admin/tenant/users", headers=headers)
        assert resp.status_code == 403
        resp = await client.get("/api/v1/admin/tenant/audit", headers=headers)
        assert resp.status_code == 403
