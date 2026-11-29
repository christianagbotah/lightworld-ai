"""Shared test fixtures: app + httpx ASGI client against an in-memory SQLite DB
with the synthetic fixture sources seeded.

Real-PostgreSQL integration tests live in tests/integration/ and run against
an actual PostgreSQL server (pgserver locally, service container in CI).
"""
from __future__ import annotations

from collections.abc import AsyncIterator

import pytest
from httpx import ASGITransport, AsyncClient

from lightworld_ai.api.app import create_app
from lightworld_ai.config import Settings
from lightworld_ai.db import init_dev_tables
from lightworld_ai.knowledge.registry import seed_synthetic_fixtures


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture
def test_settings() -> Settings:
    return Settings(
        environment="dev",
        database_url="sqlite+aiosqlite:///:memory:",
        jwt_secret="test-secret-0123456789abcdef-0123456789abcdef",
        jwt_ttl_minutes=30,
        chat_rate_limit_per_minute=100,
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


@pytest.fixture
async def auth_headers(client: AsyncClient) -> dict:
    return await register_and_login(client, "user1@example.com")
