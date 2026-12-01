"""CORS middleware-order regression tests (DIRECTIVE 012 correction).

The defect: CORSMiddleware was registered FIRST, so Starlette's reverse
registration order made it the INNERMOST layer — the global rate limiter
and the beta admission gate ran OUTSIDE the CORS layer. Consequences:

  * cross-origin OPTIONS preflights were rate-limited BEFORE CORS
    handling (a browser under an exhausted IP got a 429 with no CORS
    headers — an opaque network error instead of a legible refusal);
  * 429 refusals carried no CORS headers at all.

The correction registers CORS LAST (outermost). These tests pin:

  1. a cross-origin preflight succeeds even when the IP is exhausted;
  2. a rate-limited cross-origin request answers 429 WITH CORS headers;
  3. an unknown origin never receives Access-Control headers (no
     wildcard leak);
  4. credentials are explicitly disabled (no allow-credentials header).
"""
from __future__ import annotations

import tempfile
from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient
from tests.conftest import register_and_login

from lightworld_ai.config import Settings

ALLOWED_ORIGIN = "http://localhost:3000"
UNKNOWN_ORIGIN = "https://evil.example"


@pytest.fixture
def test_settings() -> Settings:
    # Module-local override: a tiny global limit keeps the exhaustion loop
    # fast while exercising the same middleware ordering.
    documents_dir = Path(tempfile.mkdtemp(prefix="lwa-cors-docs-"))
    return Settings(
        environment="dev",
        database_url="sqlite+aiosqlite:///:memory:",
        jwt_secret="test-secret-0123456789abcdef-0123456789abcdef",
        jwt_ttl_minutes=30,
        chat_rate_limit_per_minute=100,
        global_rate_limit_per_minute=12,
        documents_storage_root=str(documents_dir),
    )


@pytest.fixture
async def client(app) -> AsyncIterator[AsyncClient]:
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as c:
        yield c


async def _exhaust_ip_limiter(client: AsyncClient, limit: int) -> None:
    # /api/v1/health and /api/v1/ready are limiter-exempt by design;
    # exhaust against a counted path (login attempts).
    for _ in range(limit):
        await client.post(
            "/api/v1/auth/login",
            json={"email": "nobody@example.com", "password": "WrongPassword123!"},
        )
    # One more to be sure the next request is over the limit.
    await client.post(
        "/api/v1/auth/login",
        json={"email": "nobody@example.com", "password": "WrongPassword123!"},
    )


@pytest.mark.asyncio
async def test_preflight_survives_exhausted_rate_limit(app, client) -> None:
    # Exhaust the global per-IP limiter, then send a preflight: CORS
    # answers it OUTSIDE the limiter, so the browser gets a usable 200.
    settings = app.state.settings
    limit = settings.global_rate_limit_per_minute
    await _exhaust_ip_limiter(client, limit)
    response = await client.options(
        "/api/v1/chat/sessions",
        headers={
            "Origin": ALLOWED_ORIGIN,
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "authorization, content-type",
        },
    )
    assert response.status_code == 200
    assert response.headers.get("access-control-allow-origin") == ALLOWED_ORIGIN


@pytest.mark.asyncio
async def test_rate_limited_response_carries_cors_headers(app, client) -> None:
    headers = await register_and_login(client, "cors-limited@example.com")
    settings = app.state.settings
    limit = settings.global_rate_limit_per_minute
    await _exhaust_ip_limiter(client, limit)
    response = await client.get(
        "/api/v1/sessions",
        headers={"Origin": ALLOWED_ORIGIN, **headers},
    )
    assert response.status_code == 429
    assert response.headers.get("access-control-allow-origin") == ALLOWED_ORIGIN


@pytest.mark.asyncio
async def test_unknown_origin_gets_no_cors_headers(client) -> None:
    response = await client.get(
        "/api/v1/health",
        headers={"Origin": UNKNOWN_ORIGIN},
    )
    assert "access-control-allow-origin" not in response.headers


@pytest.mark.asyncio
async def test_allowed_origin_gets_cors_headers(client) -> None:
    response = await client.get(
        "/api/v1/health",
        headers={"Origin": ALLOWED_ORIGIN},
    )
    assert response.headers.get("access-control-allow-origin") == ALLOWED_ORIGIN
    assert "access-control-allow-credentials" not in response.headers


@pytest.mark.asyncio
async def test_preflight_authorization_header_accepted(client) -> None:
    response = await client.options(
        "/api/v1/chat/sessions",
        headers={
            "Origin": ALLOWED_ORIGIN,
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "authorization, content-type",
        },
    )
    assert response.status_code == 200
    allowed = response.headers.get("access-control-allow-headers", "")
    assert "authorization" in allowed.lower()
    assert "content-type" in allowed.lower()


@pytest.mark.asyncio
async def test_authenticated_cross_origin_flow_works(client) -> None:
    headers = await register_and_login(client, "cors-auth@example.com")
    response = await client.get(
        "/api/v1/sessions",
        headers={"Origin": ALLOWED_ORIGIN, **headers},
    )
    assert response.status_code == 200
    assert response.headers.get("access-control-allow-origin") == ALLOWED_ORIGIN


@pytest.mark.asyncio
async def test_code_file_put_preflight(client) -> None:
    response = await client.options(
        "/api/v1/code/projects/example/files",
        headers={
            "Origin": ALLOWED_ORIGIN,
            "Access-Control-Request-Method": "PUT",
            "Access-Control-Request-Headers": "authorization, content-type",
        },
    )
    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == ALLOWED_ORIGIN
    assert "PUT" in response.headers["access-control-allow-methods"]
