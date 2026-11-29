"""Shared test fixtures: app + httpx ASGI client against an in-memory SQLite DB
with the synthetic fixture sources seeded.

Real-PostgreSQL integration tests live in tests/integration/ and run against
an actual PostgreSQL server (pgserver locally, service container in CI).
"""
from __future__ import annotations

import tempfile
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient

from lightworld_ai.api.app import create_app
from lightworld_ai.config import Settings
from lightworld_ai.db import init_dev_tables
from lightworld_ai.knowledge.registry import seed_synthetic_fixtures
from lightworld_ai.models import UserModel
from lightworld_ai.roles import ROLE_PLATFORM_ADMIN


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture
def test_settings() -> Settings:
    # Document blobs go to a throwaway directory so tests never pollute
    # the repository working tree (DIRECTIVE 006 Task 2).
    documents_dir = Path(tempfile.mkdtemp(prefix="lwa-docs-"))
    return Settings(
        environment="dev",
        database_url="sqlite+aiosqlite:///:memory:",
        jwt_secret="test-secret-0123456789abcdef-0123456789abcdef",
        jwt_ttl_minutes=30,
        chat_rate_limit_per_minute=100,
        documents_storage_root=str(documents_dir),
    )


@pytest.fixture
async def app(test_settings: Settings):
    application = create_app(test_settings)
    await init_dev_tables(application.state.engine)
    factory = application.state.session_factory
    async with factory() as session:
        await seed_synthetic_fixtures(session)
        await session.commit()
    yield application
    await application.state.engine.dispose()


@pytest.fixture
async def client(app) -> AsyncIterator[AsyncClient]:
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as c:
        yield c


@asynccontextmanager
async def make_app_session():  # type: ignore[no-untyped-def]
    """App + live DB session on a temp SQLite file with fixtures seeded.

    Used by ingestion tests that exercise the pipeline directly against the
    database (no HTTP client).
    """
    import os
    import tempfile

    handle, path = tempfile.mkstemp(suffix=".db", prefix="lwa-ing-")
    os.close(handle)
    os.remove(path)
    settings = Settings(
        environment="dev",
        database_url=f"sqlite+aiosqlite:///{path}",
        jwt_secret="ingestion-test-secret-0123456789abcdef-0123456789ab",
        chat_rate_limit_per_minute=100,
    )
    application = create_app(settings)
    await init_dev_tables(application.state.engine)
    factory = application.state.session_factory
    session = factory()
    try:
        await seed_synthetic_fixtures(session)
        await session.commit()
        yield application, session
        await session.rollback()
    finally:
        await session.close()
        await application.state.engine.dispose()
        for suffix in ("", "-wal", "-shm"):
            try:
                os.remove(path + suffix)
            except OSError:
                pass


async def register_and_login(
    client: AsyncClient, email: str, password: str = "Password123!"
) -> dict:
    """Register a fresh user and return auth headers."""
    reg = await client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": password, "display_name": "Test User"},
    )
    assert reg.status_code == 201, reg.text
    login = await client.post(
        "/api/v1/auth/login", json={"email": email, "password": password}
    )
    assert login.status_code == 200, login.text
    token = login.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


async def provision_platform_admin(
    app, client: AsyncClient, email: str
) -> dict:
    """Provision a platform admin through the out-of-band database path
    (mirrors scripts/provision_platform_admin.py, which is the only bootstrap)
    and return freshly-issued auth headers for that administrator."""
    await register_and_login(client, email)
    factory = app.state.session_factory
    async with factory() as session:
        from sqlalchemy import select

        result = await session.execute(select(UserModel).where(UserModel.email == email))
        user = result.scalar_one()
        user.role = ROLE_PLATFORM_ADMIN
        session.add(user)
        await session.commit()
    # Fresh login: the role is read from the database on every request, so a
    # new token is issued for clarity even though the old one would also pass.
    login = await client.post(
        "/api/v1/auth/login", json={"email": email, "password": "Password123!"}
    )
    assert login.status_code == 200, login.text
    token = login.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
async def auth_headers(client: AsyncClient) -> dict:
    return await register_and_login(client, "user1@example.com")


@pytest.fixture
async def platform_admin_headers(app, client: AsyncClient) -> dict:
    """Authenticated platform administrator, provisioned out-of-band."""
    return await provision_platform_admin(app, client, "platform-admin@example.com")
