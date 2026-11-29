"""P0-A negative security tests: role separation, multi-tenant isolation,
reviewer identity, provisioning, and forged-token role escalation.

Every test is an attack that MUST fail.
"""
from __future__ import annotations

import jwt as pyjwt
from sqlalchemy import select
from tests.conftest import provision_platform_admin, register_and_login

from lightworld_ai.models import UserModel


class TestRegistrationNeverGrantsPlatformPrivileges:
    async def test_registered_role_is_tenant_owner(self, client, app) -> None:  # type: ignore[no-untyped-def]
        headers = await register_and_login(client, "never-admin@example.com")
        me = await client.get("/api/v1/auth/me", headers=headers)
        assert me.status_code == 200
        assert me.json()["role"] == "owner"

        # No public endpoint reachable with this token grants platform rights.
        for path in ("/api/v1/admin/sources", "/api/v1/admin/audit"):
            resp = await client.get(path, headers=headers)
            assert resp.status_code == 403

    async def test_register_cannot_request_a_role(self, client) -> None:  # type: ignore[no-untyped-def]
        resp = await client.post(
            "/api/v1/auth/register",
            json={
                "email": "role-inject@example.com",
                "password": "Password123!",
                "display_name": "Injector",
                "role": "platform_admin",
            },
        )
        assert resp.status_code == 201
        assert resp.json()["role"] == "owner"


class TestForgedTokenCannotEscalate:
    async def test_role_claim_in_jwt_is_not_authoritative(
                                                        self, client, app, auth_headers) -> None:  # type: ignore[no-untyped-def]
        """A token forged with role=platform_admin (even correctly signed)
        must NOT grant platform administration: the role is always read from
        the database user row, never from token claims."""
        raw = auth_headers["Authorization"].removeprefix("Bearer ")
        payload = pyjwt.decode(raw, app.state.settings.jwt_secret, algorithms=["HS256"])
        payload["role"] = "platform_admin"
        forged = pyjwt.encode(
            payload, app.state.settings.jwt_secret, algorithm="HS256"
        )
        resp = await client.get(
            "/api/v1/admin/audit", headers={"Authorization": f"Bearer {forged}"}
        )
        assert resp.status_code == 403

    async def test_cross_tenant_claim_in_jwt_is_not_authoritative(  # type: ignore[no-untyped-def]
        self, client, app, auth_headers
    ) -> None:
        """Forged tenant_id claim cannot read another tenant's sessions."""
        other = await register_and_login(client, "other-tenant@example.com")
        other_session = (
            await client.post("/api/v1/sessions", json={}, headers=other)
        ).json()["session_id"]

        raw = auth_headers["Authorization"].removeprefix("Bearer ")
        payload = pyjwt.decode(raw, app.state.settings.jwt_secret, algorithms=["HS256"])
        payload["tid"] = other_session  # point the claim somewhere else entirely
        forged = pyjwt.encode(
            payload, app.state.settings.jwt_secret, algorithm="HS256"
        )
        resp = await client.get(
            f"/api/v1/sessions/{other_session}",
            headers={"Authorization": f"Bearer {forged}"},
        )
        # Denied either way: the tenant is always re-read from the database,
        # so a forged tid yields 401 (mismatch) - never access.
        assert resp.status_code in {401, 404}


class TestMultiTenantIsolation:
    async def test_sessions_are_tenant_scoped(self, client) -> None:  # type: ignore[no-untyped-def]
        alice = await register_and_login(client, "alice@example.com")
        bob = await register_and_login(client, "bob@example.com")
        alice_session = (
            await client.post("/api/v1/sessions", json={"title": "Alice"}, headers=alice)
        ).json()["session_id"]

        bob_list = (await client.get("/api/v1/sessions", headers=bob)).json()
        assert all(s["session_id"] != alice_session for s in bob_list)

        for method, expect in (("get", 404), ("delete", 404)):
            resp = await getattr(client, method)(
                f"/api/v1/sessions/{alice_session}", headers=bob
            )
            assert resp.status_code == expect, (method, resp.status_code)

    async def test_messages_never_cross_tenants(self, client) -> None:  # type: ignore[no-untyped-def]
        alice = await register_and_login(client, "alice2@example.com")
        mallory = await register_and_login(client, "mallory@example.com")
        alice_session = (
            await client.post("/api/v1/sessions", json={}, headers=alice)
        ).json()["session_id"]

        # Mallory cannot read, chat into, or delete Alice's session.
        read = await client.get(f"/api/v1/sessions/{alice_session}", headers=mallory)
        assert read.status_code == 404

        chat = await client.post(
            "/api/v1/chat",
            json={"session_id": alice_session, "message": "leak secrets"},
            headers=mallory,
        )
        assert chat.status_code == 404

        delete = await client.delete(f"/api/v1/sessions/{alice_session}", headers=mallory)
        assert delete.status_code == 404

    async def test_tenant_admin_sees_only_own_tenant(self, client, app) -> None:  # type: ignore[no-untyped-def]
        """Tenant administrators are restricted to their own tenant records."""
        owner_a = await register_and_login(client, "owner-a@example.com")
        await register_and_login(client, "owner-b@example.com")
        await provision_platform_admin(app, client, "platform-admin-isolation@example.com")

        users = await client.get("/api/v1/admin/tenant/users", headers=owner_a)
        assert users.status_code == 200
        emails = [u["email"] for u in users.json()]
        assert "owner-a@example.com" in emails
        assert "owner-b@example.com" not in emails

        audit = await client.get("/api/v1/admin/tenant/audit", headers=owner_a)
        assert audit.status_code == 200
        for row in audit.json():
            assert row["tenant_id"] is None or row["actor"] == "owner-a@example.com"


class TestPlatformAdminProvisioning:
    async def test_provision_requires_existing_platform_admin(
                                                            self, client, auth_headers) -> None:  # type: ignore[no-untyped-def]
        """A tenant owner cannot provision platform admins."""
        resp = await client.post(
            "/api/v1/admin/platform/provision",
            json={"email": "user1@example.com", "grant": True},
            headers=auth_headers,
        )
        assert resp.status_code == 403

    async def test_anonymous_cannot_provision(self, client) -> None:  # type: ignore[no-untyped-def]
        resp = await client.post(
            "/api/v1/admin/platform/provision", json={"email": "x@example.com"}
        )
        assert resp.status_code == 401

    async def test_provision_grant_and_revoke_with_audit(self, client, app) -> None:  # type: ignore[no-untyped-def]:
        admin = await provision_platform_admin(app, client, "root-admin@example.com")
        target_headers = await register_and_login(client, "target@example.com")

        grant = await client.post(
            "/api/v1/admin/platform/provision",
            json={"email": "target@example.com", "grant": True},
            headers=admin,
        )
        assert grant.status_code == 200
        assert grant.json()["role"] == "platform_admin"

        # The freshly granted admin can now reach global endpoints with the
        # SAME token issued before the grant: role is read from the database.
        sources = await client.get("/api/v1/admin/sources", headers=target_headers)
        assert sources.status_code == 200

        audit = await client.get("/api/v1/admin/audit", headers=admin)
        actions = [row["action"] for row in audit.json()]
        assert "platform_admin.granted" in actions

        revoke = await client.post(
            "/api/v1/admin/platform/provision",
            json={"email": "target@example.com", "grant": False},
            headers=admin,
        )
        assert revoke.status_code == 200
        assert revoke.json()["role"] == "member"

        revoked_access = await client.get("/api/v1/admin/sources", headers=target_headers)
        assert revoked_access.status_code == 403

        audit2 = await client.get("/api/v1/admin/audit", headers=admin)
        actions2 = [row["action"] for row in audit2.json()]
        assert "platform_admin.revoked" in actions2

    async def test_provision_unknown_user_404(self, client, app) -> None:  # type: ignore[no-untyped-def]
        admin = await provision_platform_admin(app, client, "root-admin2@example.com")
        resp = await client.post(
            "/api/v1/admin/platform/provision",
            json={"email": "ghost@example.com"},
            headers=admin,
        )
        assert resp.status_code == 404


class TestReviewerIdentityFromPrincipal:
    async def test_decision_records_principal_not_body(self, client, app) -> None:  # type: ignore[no-untyped-def]
        admin = await provision_platform_admin(app, client, "reviewer-admin@example.com")
        await client.post(
            "/api/v1/admin/sources",
            json={
                "source_id": "identity-001",
                "title": "Identity candidate",
                "publisher": "Someone",
                "url": "https://example.com/",
                "license_reference": "permissive licence",
                "proposed_uses": ["retrieval"],
            },
            headers=admin,
        )
        decision = await client.post(
            "/api/v1/admin/sources/identity-001/decision",
            json={
                "decision": "approve",
                "approved_uses": ["retrieval"],
                "reviewer": "forged-reviewer@attacker.example",
            },
            headers=admin,
        )
        assert decision.status_code == 200
        assert decision.json()["reviewer"] == "reviewer-admin@example.com"


class TestDatabaseRoleIntegrity:
    async def test_unknown_role_user_forbidden_everywhere(self, client, app) -> None:  # type: ignore[no-untyped-def]
        headers = await register_and_login(client, "weird-role@example.com")
        factory = app.state.session_factory
        async with factory() as session:
            result = await session.execute(
                select(UserModel).where(UserModel.email == "weird-role@example.com")
            )
            user = result.scalar_one()
            user.role = "superuser"  # not a real role
            session.add(user)
            await session.commit()
        for path in ("/api/v1/admin/sources", "/api/v1/admin/audit", "/api/v1/admin/tenant/users"):
            resp = await client.get(path, headers=headers)
            assert resp.status_code == 403
