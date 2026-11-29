"""Real PostgreSQL integration tests.

Resolution order for the server under test:
1. ``LIGHTWORLD_TEST_POSTGRES_DSN`` env var (CI service container)
2. local embedded PostgreSQL via the ``pgserver`` package (real PostgreSQL
   binaries; tests run against genuine PostgreSQL, not a mock)
3. otherwise SKIP with an explicit reason

Coverage:
  * Alembic ``upgrade head`` produces the schema
  * full authenticated API journey over PostgreSQL
  * tenant isolation verified with raw SQL
  * ``downgrade base`` -> ``upgrade head`` reversibility
"""
from __future__ import annotations

import json
import os
import sys
from collections.abc import AsyncIterator

import pytest

pytestmark = pytest.mark.integration

_REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, os.path.join(_REPO_ROOT, "src"))
sys.path.insert(0, _REPO_ROOT)


def _resolve_dsn() -> str:
    explicit = os.environ.get("LIGHTWORLD_TEST_POSTGRES_DSN")
    if explicit:
        return explicit
    try:
        import pgserver
    except ImportError:
        pytest.skip("no PostgreSQL available: set LIGHTWORLD_TEST_POSTGRES_DSN "
                    "or install pgserver for an embedded PostgreSQL server")
    server = pgserver.get_server("/tmp/lwa_pg_integration")
    uri = server.get_uri()  # postgresql://...
    return uri.replace("postgresql://", "postgresql+psycopg://", 1)


def _sync_dsn(async_dsn: str) -> str:
    return async_dsn  # psycopg3 DSN works for both sync and async engines


def _raw_dsn(sqlalchemy_dsn: str) -> str:
    """Plain libpq DSN for direct psycopg.connect (no +psycopg suffix)."""
    return sqlalchemy_dsn.replace("postgresql+psycopg://", "postgresql://", 1)


@pytest.fixture(scope="module")
def pg_dsn() -> str:
    return _resolve_dsn()


@pytest.fixture(scope="module")
def migrated_dsn(pg_dsn: str) -> str:
    """Run alembic upgrade head against the real server. Returns async DSN."""
    from alembic import command
    from alembic.config import Config

    cfg = Config(os.path.join(_REPO_ROOT, "alembic.ini"))
    cfg.set_main_option("script_location", os.path.join(_REPO_ROOT, "alembic"))
    os.environ["LIGHTWORLD_DATABASE_URL"] = _sync_dsn(pg_dsn)
    command.upgrade(cfg, "head")
    return pg_dsn


@pytest.fixture
async def pg_client(migrated_dsn: str) -> AsyncIterator:
    from httpx import ASGITransport, AsyncClient

    from lightworld_ai.api.app import create_app
    from lightworld_ai.config import Settings

    settings = Settings(
        environment="dev",
        database_url=migrated_dsn,
        jwt_secret="pg-integration-secret-0123456789abcdef",
        chat_rate_limit_per_minute=1000,
    )
    app = create_app(settings)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as c:
        yield c
    await app.state.engine.dispose()


class TestPostgresIntegration:
    async def test_health_and_readiness_over_postgres(self, pg_client) -> None:  # type: ignore[no-untyped-def]
        health = await pg_client.get("/api/v1/health")
        assert health.status_code == 200
        ready = await pg_client.get("/api/v1/ready")
        assert ready.status_code == 200
        assert ready.json()["checks"]["database"] == "ok"

    async def test_full_authenticated_journey_over_postgres(
        self, pg_client, migrated_dsn: str
    ) -> None:
        reg = await pg_client.post(
            "/api/v1/auth/register",
            json={
                "email": "pg-user@example.com",
                "password": "Password123!",
                "display_name": "PG User",
            },
        )
        assert reg.status_code == 201
        login = await pg_client.post(
            "/api/v1/auth/login",
            json={"email": "pg-user@example.com", "password": "Password123!"},
        )
        assert login.status_code == 200
        headers = {"Authorization": f"Bearer {login.json()['access_token']}"}

        # P0-A: the registered user is a TENANT OWNER; global admin endpoints
        # must reject them. Provision a platform admin through the out-of-band
        # database path (mirrors scripts/provision_platform_admin.py) to drive
        # the admin workflow.
        denied = await pg_client.post("/api/v1/admin/fixtures/seed", headers=headers)
        assert denied.status_code == 403, "tenant owner must not reach global admin"

        import psycopg

        from lightworld_ai.roles import ROLE_PLATFORM_ADMIN

        sync_dsn = _raw_dsn(migrated_dsn)
        with psycopg.connect(sync_dsn) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "UPDATE users SET role = %s WHERE email = %s",
                    (ROLE_PLATFORM_ADMIN, "pg-user@example.com"),
                )
        admin_login = await pg_client.post(
            "/api/v1/auth/login",
            json={"email": "pg-user@example.com", "password": "Password123!"},
        )
        admin_headers = {
            "Authorization": f"Bearer {admin_login.json()['access_token']}"
        }

        # seed synthetic fixtures through the platform-admin workflow
        seeded = await pg_client.post("/api/v1/admin/fixtures/seed", headers=admin_headers)
        assert seeded.status_code == 200 and seeded.json()

        session_id = (
            await pg_client.post("/api/v1/sessions", json={}, headers=headers)
        ).json()["session_id"]

        content = ""
        done = None
        async with pg_client.stream(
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
                        elif line.startswith("data: "):
                            data = line.removeprefix("data: ")
                    if not name:
                        continue
                    payload = json.loads(data) if data else {}
                    if name == "delta":
                        content += payload.get("content", "")
                    elif name == "done":
                        done = payload
                    elif name == "error":
                        raise AssertionError(f"unexpected error frame: {payload}")
        assert done is not None and done["grounded"] is True
        assert done["citations"]
        assert content.strip()

        # raw SQL verification: messages persisted in PostgreSQL
        import psycopg

        sync = _raw_dsn(migrated_dsn)
        with psycopg.connect(sync) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT role, content, provider, grounded, citations "
                    "FROM messages WHERE session_id = %s ORDER BY created_at",
                    (session_id,),
                )
                rows = cur.fetchall()
        assert len(rows) == 2
        assistant = rows[1]
        assert assistant[0] == "assistant"
        assert assistant[2] == "deterministic-v1"
        assert assistant[3] is True
        assert assistant[4]  # citations JSON persisted

    async def test_tenant_isolation_verified_by_sql(self, pg_client, migrated_dsn: str) -> None:  # type: ignore[no-untyped-def]
        import psycopg

        a = await pg_client.post(
            "/api/v1/auth/register",
            json={
                "email": "iso-a@example.com",
                "password": "Password123!",
                "display_name": "A",
            },
        )
        b = await pg_client.post(
            "/api/v1/auth/register",
            json={
                "email": "iso-b@example.com",
                "password": "Password123!",
                "display_name": "B",
            },
        )
        tenant_a, tenant_b = a.json()["tenant_id"], b.json()["tenant_id"]
        assert tenant_a != tenant_b

        login_a = (
            await pg_client.post(
                "/api/v1/auth/login",
                json={"email": "iso-a@example.com", "password": "Password123!"},
            )
        ).json()
        headers_a = {"Authorization": f"Bearer {login_a['access_token']}"}
        session_a = (
            await pg_client.post("/api/v1/sessions", json={}, headers=headers_a)
        ).json()["session_id"]

        with psycopg.connect(_raw_dsn(migrated_dsn)) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT tenant_id FROM chat_sessions WHERE id = %s",
                    (session_a,),
                )
                row_tenant = cur.fetchone()[0]
                cur.execute(
                    "SELECT count(*) FROM chat_sessions "
                    "WHERE tenant_id = %s AND id = %s",
                    (tenant_b, session_a),
                )
                cross = cur.fetchone()[0]
        assert row_tenant == tenant_a
        assert cross == 0

        # B cannot retrieve A's session via the API either
        login_b = (
            await pg_client.post(
                "/api/v1/auth/login",
                json={"email": "iso-b@example.com", "password": "Password123!"},
            )
        ).json()
        resp = await pg_client.get(
            f"/api/v1/sessions/{session_a}",
            headers={"Authorization": f"Bearer {login_b['access_token']}"},
        )
        assert resp.status_code == 404


def test_migrations_reversible(pg_dsn: str) -> None:
    from alembic import command
    from alembic.config import Config

    cfg = Config(os.path.join(_REPO_ROOT, "alembic.ini"))
    cfg.set_main_option("script_location", os.path.join(_REPO_ROOT, "alembic"))
    os.environ["LIGHTWORLD_DATABASE_URL"] = _sync_dsn(pg_dsn)
    command.downgrade(cfg, "base")
    command.upgrade(cfg, "head")
