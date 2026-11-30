"""DIRECTIVE 011 Task 5: application-level controlled-beta admission.

The admission contract under test - invitations, consents and records are
FORMS; the MIDDLEWARE is the gate:

* ENFORCED mode: every authenticated /api/v1 request (except health/
  readiness, login and the beta self-service surface) is admitted ONLY
  with an ACTIVE participation. Direct navigation to ANY gated API path
  without admission returns 403 with the honest participation state.
* Invitation acceptance: registration is invitation-only (a live code is
  required at registration; the consented redemption happens afterwards
  through the normal flow and THEN access is granted).
* Authorization: an active participant reaches the product surface; a
  user without admission cannot.
* Revoked participation: an administrator revokes one participant's
  admission -> every gated request is refused from that moment.
* Left participation: leaving the program closes access.
* Unauthorized API calls: unauthenticated requests still get 401 from the
  route auth (the gate never replaces authentication); platform admins
  remain admitted (they administer the program; their admin routes stay
  role-gated).
* OFF mode (default): no gate - normal access.
"""
from __future__ import annotations

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from lightworld_ai.api.app import create_app
from lightworld_ai.billing import beta_program
from lightworld_ai.config import Settings
from lightworld_ai.db import init_dev_tables, session_iterator
from lightworld_ai.knowledge.registry import seed_synthetic_fixtures
from lightworld_ai.models import UserModel
from lightworld_ai.roles import ROLE_PLATFORM_ADMIN

pytestmark = pytest.mark.asyncio

_INVITE_EMAILS = 0
_INVITE_CODE = ""  # minted by the enforced_app fixture
_ENFORCED_APP = None  # the module-scoped app fixture


def _next_email(prefix: str) -> str:
    global _INVITE_EMAILS
    _INVITE_EMAILS += 1
    return f"{prefix}-{_INVITE_EMAILS:03d}@example.com"


@pytest.fixture(scope="module")
def enforced_app(tmp_path_factory: pytest.TempPathFactory):
    """The real app with the beta admission gate ENFORCED + one live invite."""
    import tempfile

    documents_dir = tempfile.mkdtemp(prefix="lwa-beta-gate-docs-")
    db_path = tmp_path_factory.mktemp("beta-gate") / "gate.db"
    settings = Settings(
        environment="dev",
        database_url=f"sqlite+aiosqlite:///{db_path}",
        jwt_secret="test-secret-0123456789abcdef-0123456789abcdef",
        documents_storage_root=documents_dir,
        beta_access_enforcement="enforced",
        rate_limit_backend="memory",
        chat_rate_limit_per_minute=100,
    )
    application = create_app(settings)
    import asyncio

    async def _setup() -> str:
        await init_dev_tables(application.state.engine)
        factory = application.state.session_factory
        async with factory() as session:
            await seed_synthetic_fixtures(session)
            await session.commit()
        async for session in session_iterator(factory):
            invite = await beta_program.create_invite(
                session,
                cohort="d011-enforcement-tests",
                max_redemptions=100,
                created_by="enforcement-fixture",
            )
            return str(invite.code)

    global _INVITE_CODE, _ENFORCED_APP
    _INVITE_CODE = asyncio.run(_setup())
    _ENFORCED_APP = application
    yield application
    asyncio.run(application.state.engine.dispose())


@pytest.fixture
async def beta_client(enforced_app) -> AsyncClient:
    transport = ASGITransport(app=enforced_app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as c:
        yield c


async def _admit(beta_client: AsyncClient, prefix: str) -> tuple[dict[str, str], str]:
    """Register (invitation-only) + login + CONSENTED redemption."""
    email = _next_email(prefix)
    code = _INVITE_CODE
    reg = await beta_client.post(
        "/api/v1/auth/register",
        json={
            "email": email,
            "password": "Beta-Password-011!",
            "display_name": "Beta User",
            "beta_invite_code": code,
        },
    )
    assert reg.status_code == 201, reg.text
    login = await beta_client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": "Beta-Password-011!"},
    )
    assert login.status_code == 200, login.text
    headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
    redemption = await beta_client.post(
        "/api/v1/commercial/beta/redeem",
        json={
            "code": code,
            "accept_terms_version": beta_program.BETA_TERMS_VERSION,
        },
        headers=headers,
    )
    assert redemption.status_code == 201, redemption.text
    return headers, email


async def _register_only(beta_client: AsyncClient, prefix: str) -> dict[str, str]:
    """Register (invitation-only) + login WITHOUT redeeming (no admission)."""
    email = _next_email(prefix)
    code = _INVITE_CODE
    reg = await beta_client.post(
        "/api/v1/auth/register",
        json={
            "email": email,
            "password": "Beta-Password-011!",
            "display_name": "Beta User",
            "beta_invite_code": code,
        },
    )
    assert reg.status_code == 201, reg.text
    login = await beta_client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": "Beta-Password-011!"},
    )
    return {"Authorization": f"Bearer {login.json()['access_token']}"}


async def _platform_admin(beta_client: AsyncClient) -> dict[str, str]:
    """Register + promote + fresh login for a platform administrator."""
    email = _next_email("admin")
    code = _INVITE_CODE
    reg = await beta_client.post(
        "/api/v1/auth/register",
        json={
            "email": email,
            "password": "Admin-Password-011!",
            "display_name": "Platform Admin",
            "beta_invite_code": code,
        },
    )
    assert reg.status_code == 201, reg.text

    factory = _ENFORCED_APP.state.session_factory  # type: ignore[attr-defined]
    async with factory() as session:
        row = (
            await session.execute(select(UserModel).where(UserModel.email == email))
        ).scalar_one()
        row.role = ROLE_PLATFORM_ADMIN
        session.add(row)
        await session.commit()
    login = await beta_client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": "Admin-Password-011!"},
    )
    return {"Authorization": f"Bearer {login.json()['access_token']}"}


async def _user_id(email: str) -> str:
    factory = _ENFORCED_APP.state.session_factory  # type: ignore[attr-defined]  # type: ignore[attr-defined]
    async with factory() as session:
        row = (
            await session.execute(select(UserModel).where(UserModel.email == email))
        ).scalar_one()
        return str(row.id)


class TestBetaAccessEnforcement:
    async def test_unadmitted_user_blocked_on_every_gated_path(
        self, beta_client: AsyncClient
    ) -> None:
        headers = await _register_only(beta_client, "unadmitted")
        gated = (
            ("/api/v1/sessions", "GET"),
            ("/api/v1/documents", "GET"),
            ("/api/v1/languages", "GET"),
            ("/api/v1/billing/plans", "GET"),
            ("/api/v1/admin/metrics", "GET"),
        )
        for path, method in gated:
            response = await beta_client.request(method, path, headers=headers)
            assert response.status_code == 403, (
                f"{method} {path} must be gated for an unadmitted user, "
                f"got HTTP {response.status_code}"
            )
            body = response.json()
            assert body.get("code") == "beta_access_required"
            assert body.get("participation_state") == "not-invited"

    async def test_unauthenticated_calls_still_get_401(
        self, beta_client: AsyncClient
    ) -> None:
        response = await beta_client.get("/api/v1/sessions")
        assert response.status_code == 401

    async def test_health_and_login_remain_reachable(
        self, beta_client: AsyncClient
    ) -> None:
        assert (
            await beta_client.get("/api/v1/health")
        ).status_code == 200
        assert (
            await beta_client.get("/api/v1/ready")
        ).status_code == 200

    async def test_invitation_acceptance_grants_access(
        self, beta_client: AsyncClient
    ) -> None:
        headers = await _register_only(beta_client, "pre-admit")
        blocked = await beta_client.get("/api/v1/sessions", headers=headers)
        assert blocked.status_code == 403
        # The CONSENTED redemption (the invitation acceptance) is what
        # admits the user - a registration record alone never did.
        redemption = await beta_client.post(
            "/api/v1/commercial/beta/redeem",
            json={
                "code": _INVITE_CODE,
                "accept_terms_version": beta_program.BETA_TERMS_VERSION,
            },
            headers=headers,
        )
        assert redemption.status_code == 201
        assert redemption.json()["status"] == "active"
        allowed = await beta_client.get("/api/v1/sessions", headers=headers)
        assert allowed.status_code == 200

    async def test_revoked_participation_refuses_access(
        self, beta_client: AsyncClient
    ) -> None:
        headers, email = await _admit(beta_client, "to-revoke")
        assert (
            await beta_client.get("/api/v1/sessions", headers=headers)
        ).status_code == 200
        admin_headers = await _platform_admin(beta_client)
        user_id = await _user_id(email)
        participants = await beta_client.get(
            "/api/v1/commercial/beta/participants", headers=admin_headers
        )
        assert participants.status_code == 200
        target = next(
            p for p in participants.json() if p["user_id"] == user_id
        )
        revoked = await beta_client.post(
            f"/api/v1/commercial/beta/participants/{target['id']}/revoke",
            headers=admin_headers,
        )
        assert revoked.status_code == 200
        assert revoked.json()["status"] == "revoked"
        assert revoked.json()["revoked_at"]
        refused = await beta_client.get("/api/v1/sessions", headers=headers)
        assert refused.status_code == 403
        assert refused.json()["participation_state"] == "revoked"

    async def test_leaving_the_program_closes_access(
        self, beta_client: AsyncClient
    ) -> None:
        headers, _ = await _admit(beta_client, "leaving")
        left = await beta_client.post(
            "/api/v1/commercial/beta/leave", headers=headers
        )
        assert left.status_code == 200
        refused = await beta_client.get("/api/v1/sessions", headers=headers)
        assert refused.status_code == 403
        assert refused.json()["participation_state"] == "left"

    async def test_registration_is_invitation_only(
        self, beta_client: AsyncClient
    ) -> None:
        response = await beta_client.post(
            "/api/v1/auth/register",
            json={
                "email": _next_email("no-invite"),
                "password": "No-Invite-011!",
                "display_name": "No Invite",
            },
        )
        assert response.status_code == 403
        assert "invitation-only" in response.json()["detail"]

    async def test_registration_with_dead_code_refused(
        self, beta_client: AsyncClient
    ) -> None:
        response = await beta_client.post(
            "/api/v1/auth/register",
            json={
                "email": _next_email("dead-code"),
                "password": "Dead-Code-011!",
                "display_name": "Dead Code",
                "beta_invite_code": "BETA-DOES-NOT-EXIST",
            },
        )
        assert response.status_code == 403
        assert "not recognized" in response.json()["detail"]

    async def test_platform_admin_remains_admitted_without_participation(
        self, beta_client: AsyncClient
    ) -> None:
        admin_headers = await _platform_admin(beta_client)
        response = await beta_client.get(
            "/api/v1/sessions", headers=admin_headers
        )
        assert response.status_code == 200
        # The privileged surface stays role-gated: the platform admin
        # reaches the beta administration surface.
        invites = await beta_client.get(
            "/api/v1/commercial/beta/invites", headers=admin_headers
        )
        assert invites.status_code == 200

    async def test_non_admin_cannot_revoke_participation(
        self, beta_client: AsyncClient
    ) -> None:
        headers, _ = await _admit(beta_client, "rogue")
        response = await beta_client.post(
            "/api/v1/commercial/beta/particients/whatever/revoke",
            headers=headers,
        )
        assert response.status_code in (403, 404)

    async def test_off_mode_keeps_normal_access(self, tmp_path) -> None:  # type: ignore[no-untyped-def]
        import tempfile

        settings = Settings(
            environment="dev",
            database_url=f"sqlite+aiosqlite:///{tmp_path / 'off.db'}",
            jwt_secret="test-secret-0123456789abcdef-0123456789abcdef",
            documents_storage_root=tempfile.mkdtemp(prefix="lwa-off-docs-"),
            rate_limit_backend="memory",
        )
        application = create_app(settings)

        await init_dev_tables(application.state.engine)
        transport = ASGITransport(app=application)
        async with AsyncClient(transport=transport, base_url="http://testserver") as c:
            reg = await c.post(
                "/api/v1/auth/register",
                json={
                    "email": "beta-off@example.com",
                    "password": "Off-Password-011!",
                    "display_name": "Off Mode",
                },
            )
            assert reg.status_code == 201
            login = await c.post(
                "/api/v1/auth/login",
                json={
                    "email": "beta-off@example.com",
                    "password": "Off-Password-011!",
                },
            )
            headers = {
                "Authorization": f"Bearer {login.json()['access_token']}"
            }
            sessions = await c.get("/api/v1/sessions", headers=headers)
            assert sessions.status_code == 200
        await application.state.engine.dispose()
