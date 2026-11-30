"""DIRECTIVE 004-D: real-PostgreSQL cancellation/concurrency/persistence
regression tests.

Everything here runs against GENUINE PostgreSQL (same resolution order as
test_postgres_integration.py: explicit DSN or the embedded pgserver).

Coverage:
  * mid-stream client cancellation over real PostgreSQL: the interrupted
    assistant marker message and the chat.interrupted audit event are
    PERSISTED in PostgreSQL, and no done frame escapes;
  * persistence-before-done over PostgreSQL: after the done frame the
    assistant message is committed exactly once (no duplicates, not
    interrupted);
  * disconnect AFTER the DB commit cannot create a duplicate interrupted
    marker message over PostgreSQL (completion flag set immediately after
    the commit);
  * concurrency: parallel chat streams persist correctly on real PostgreSQL
    (unique ids, all complete) and two tenants remain isolated (verified
    with raw SQL through psycopg).
"""
from __future__ import annotations

import asyncio
import json
import os
import sys
from collections.abc import AsyncIterator

import pytest

pytestmark = pytest.mark.integration

_REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, _REPO_ROOT)
sys.path.insert(0, os.path.join(_REPO_ROOT, "src"))


def _resolve_dsn() -> str:
    explicit = os.environ.get("LIGHTWORLD_TEST_POSTGRES_DSN")
    if explicit:
        return explicit
    try:
        import pgserver
    except ImportError:
        pytest.skip(
            "no PostgreSQL available: set LIGHTWORLD_TEST_POSTGRES_DSN "
            "or install pgserver for an embedded PostgreSQL server"
        )
    server = pgserver.get_server("/tmp/lwa_pg_reliability")
    uri = server.get_uri()
    return uri.replace("postgresql://", "postgresql+psycopg://", 1)


def _raw_dsn(async_dsn: str) -> str:
    return async_dsn.replace("postgresql+psycopg://", "postgresql://", 1)


@pytest.fixture(scope="module")
def reliability_dsn() -> str:
    from alembic import command
    from alembic.config import Config

    dsn = _resolve_dsn()
    cfg = Config(os.path.join(_REPO_ROOT, "alembic.ini"))
    cfg.set_main_option("script_location", os.path.join(_REPO_ROOT, "alembic"))
    os.environ["LIGHTWORLD_DATABASE_URL"] = dsn
    command.downgrade(cfg, "base")
    command.upgrade(cfg, "head")
    return dsn


@pytest.fixture
async def pg_reliability_app(reliability_dsn: str) -> AsyncIterator:
    from lightworld_ai.api.app import create_app
    from lightworld_ai.config import Settings
    from lightworld_ai.knowledge.registry import seed_synthetic_fixtures

    settings = Settings(
        environment="dev",
        database_url=reliability_dsn,
        jwt_secret="pg-reliability-secret-0123456789abcdef",
        chat_rate_limit_per_minute=1000,
    )
    app = create_app(settings)
    factory = app.state.session_factory
    async with factory() as session:
        await seed_synthetic_fixtures(session)
        await session.commit()
    yield app
    await app.state.engine.dispose()


async def _register_and_session(app, email: str) -> tuple[dict, str]:  # type: ignore[no-untyped-def]
    from httpx import ASGITransport, AsyncClient
    from tests.conftest import register_and_login

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://testserver"
    ) as client:
        headers = await register_and_login(client, email)
        session_id = (
            await client.post("/api/v1/sessions", json={}, headers=headers)
        ).json()["session_id"]
    return headers, session_id


async def _chat_frames(app, headers: dict, session_id: str, message: str):  # type: ignore[no-untyped-def]
    from httpx import ASGITransport, AsyncClient

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://testserver"
    ) as client:
        async with client.stream(
            "POST",
            "/api/v1/chat",
            json={"session_id": session_id, "message": message},
            headers=headers,
        ) as response:
            assert response.status_code == 200
            buffer = ""
            frames: list[tuple[str, dict]] = []
            async for chunk in response.aiter_bytes():
                buffer += chunk.decode("utf-8")
                while "\n\n" in buffer:
                    raw, buffer = buffer.split("\n\n", 1)
                    name = ""
                    data = ""
                    for line in raw.split("\n"):
                        if line.startswith("event: "):
                            name = line.removeprefix("event: ").strip()
                        elif line.startswith("data: "):
                            data = line.removeprefix("data: ")
                    if name:
                        frames.append((name, json.loads(data) if data else {}))
            return frames


class TestPostgresCancellation:
    async def test_midstream_disconnect_persists_marker_on_postgres(
        self, pg_reliability_app, reliability_dsn: str
    ) -> None:  # type: ignore[no-untyped-def]
        app = pg_reliability_app
        headers, session_id = await _register_and_session(app, "pg-cancel@example.com")

        token = headers["Authorization"].removeprefix("Bearer ")
        payload = json.dumps(
            {"session_id": session_id, "message": "cocoa throughput fixture"}
        ).encode()
        scope = {
            "type": "http",
            "asgi": {"version": "3.0"},
            "http_version": "1.1",
            "method": "POST",
            "scheme": "http",
            "path": "/api/v1/chat",
            "raw_path": b"/api/v1/chat",
            "query_string": b"",
            "headers": [
                (b"authorization", f"Bearer {token}".encode()),
                (b"content-type", b"application/json"),
                (b"content-length", str(len(payload)).encode()),
            ],
            "client": ("127.0.0.1", 4242),
            "server": ("testserver", 80),
        }
        sent: list[dict] = []
        calls = {"n": 0}

        async def receive() -> dict:
            calls["n"] += 1
            if calls["n"] == 1:
                return {"type": "http.request", "body": payload, "more_body": False}
            return {"type": "http.disconnect"}

        async def send(message: dict) -> None:
            sent.append(message)

        await app(scope, receive, send)  # type: ignore[operator, arg-type]
        await app.state.engine.dispose()
        # The interrupted marker runs on a DEDICATED engine against real
        # PostgreSQL; allow it to land.
        await asyncio.sleep(1.0)

        # Raw-SQL verification through psycopg (not the ORM path).
        import psycopg

        with psycopg.connect(_raw_dsn(reliability_dsn)) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT role, content, interrupted, grounded FROM messages "
                    "WHERE session_id = %s ORDER BY created_at, id",
                    (session_id,),
                )
                rows = cur.fetchall()
        assert len(rows) == 2, f"expected user + interrupted marker, got {rows}"
        assert rows[0][0] == "user"
        assert rows[1][0] == "assistant"
        assert rows[1][2] is True, "interrupted marker must be persisted on PG"
        assert rows[1][3] is False

        with psycopg.connect(_raw_dsn(reliability_dsn)) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT COUNT(*) FROM audit_events WHERE action = 'chat.interrupted' "
                    "AND detail->>'session_id' = %s",
                    (session_id,),
                )
                (count,) = cur.fetchone()
        assert count == 1

        body = b"".join(m.get("body", b"") for m in sent if m["type"] == "http.response.body")
        assert b"event: done" not in body

    async def test_disconnect_after_commit_no_duplicate_marker_on_postgres(
        self, pg_reliability_app, reliability_dsn: str
    ) -> None:  # type: ignore[no-untyped-def]
        app = pg_reliability_app
        headers, session_id = await _register_and_session(app, "pg-postcommit@example.com")

        # A provider emitting exactly two deltas + one citation + done so the
        # post-commit window is deterministic (see the unit-test twin).
        from lightworld_ai.gateway.base import (
            CitationEvent,
            DeltaEvent,
            DoneEvent,
        )
        from lightworld_ai.text_contract import (
            ABSTENTION_TEMPLATE,
            GROUNDING_PREFIX,
            SYNTHETIC_CAUTION,
        )

        class TwoDeltaProvider:
            name = "pg-two-delta"

            async def generate(self, question, context, history):  # type: ignore[no-untyped-def]
                if not context:
                    yield DoneEvent(
                        message_id="m-pg-abstain",
                        content=ABSTENTION_TEMPLATE,
                        grounded=False,
                        provider=self.name,
                        citations=[],
                    )
                    return
                chunk = context[0]
                first_sentence = chunk.content.split(". ")[0].rstrip(".") + "."
                answer = f"{GROUNDING_PREFIX} {first_sentence}"
                if chunk.source.synthetic:
                    answer = f"{answer} {SYNTHETIC_CAUTION}"
                citation = CitationEvent(
                    index=1,
                    source_id=chunk.source_id,
                    title=chunk.source.title,
                    publisher=chunk.source.publisher,
                    url=chunk.source.url,
                    license_reference=chunk.source.license_reference,
                    synthetic=chunk.source.synthetic,
                    excerpt=first_sentence[:240],
                    score=round(chunk.score, 4),
                    content_version=chunk.source.content_version,
                    refreshed_at=chunk.source.refreshed_at,
                )
                half = len(answer) // 2
                yield DeltaEvent(content=answer[:half])
                yield DeltaEvent(content=answer[half:])
                yield citation
                yield DoneEvent(
                    message_id="m-pg-postcommit",
                    content=answer,
                    grounded=True,
                    provider=self.name,
                    citations=[citation],
                )

        app.state.chat_provider = TwoDeltaProvider()

        token = headers["Authorization"].removeprefix("Bearer ")
        payload = json.dumps(
            {"session_id": session_id, "message": "cocoa throughput fixture"}
        ).encode()
        scope = {
            "type": "http",
            "asgi": {"version": "3.0"},
            "http_version": "1.1",
            "method": "POST",
            "scheme": "http",
            "path": "/api/v1/chat",
            "raw_path": b"/api/v1/chat",
            "query_string": b"",
            "headers": [
                (b"authorization", f"Bearer {token}".encode()),
                (b"content-type", b"application/json"),
                (b"content-length", str(len(payload)).encode()),
            ],
            "client": ("127.0.0.1", 4243),
            "server": ("testserver", 80),
        }
        sent: list[dict] = []
        calls = {"n": 0}
        body_sends = {"n": 0}
        enough_sent = asyncio.Event()

        async def receive() -> dict:
            calls["n"] += 1
            if calls["n"] == 1:
                return {"type": "http.request", "body": payload, "more_body": False}
            await enough_sent.wait()
            return {"type": "http.disconnect"}

        async def send(message: dict) -> None:
            sent.append(message)
            if message["type"] == "http.response.body":
                body_sends["n"] += 1
                # The CITATION frame is the first POST-COMMIT yield: the
                # message is already committed once it has been sent.
                # (Content-aware rather than count-based: the routing
                # frame and any future informational frames shift the
                # body-send count without changing the commit point.)
                body_bytes = message.get("body", b"") or b""
                if b"event: citation" in body_bytes:
                    enough_sent.set()

        await app(scope, receive, send)  # type: ignore[operator, arg-type]
        await app.state.engine.dispose()
        await asyncio.sleep(1.0)

        import psycopg

        with psycopg.connect(_raw_dsn(reliability_dsn)) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT role, interrupted, grounded FROM messages "
                    "WHERE session_id = %s ORDER BY created_at, id",
                    (session_id,),
                )
                rows = cur.fetchall()
                cur.execute(
                    "SELECT COUNT(*) FROM audit_events WHERE action = 'chat.interrupted' "
                    "AND detail->>'session_id' = %s",
                    (session_id,),
                )
                (interrupted_events,) = cur.fetchone()

        assert len(rows) == 2, f"disconnect-after-commit must not duplicate: {rows}"
        assert rows[1] == ("assistant", False, True), rows
        assert interrupted_events == 0, "no chat.interrupted after a committed message"


class TestPostgresPersistenceAndConcurrency:
    async def test_done_after_commit_persists_once_on_postgres(
        self, pg_reliability_app
    ) -> None:  # type: ignore[no-untyped-def]
        app = pg_reliability_app
        headers, session_id = await _register_and_session(app, "pg-persist@example.com")
        frames = await _chat_frames(app, headers, session_id, "cocoa throughput fixture")
        names = [name for name, _ in frames]
        assert "done" in names
        done = [data for name, data in frames if name == "done"][0]
        assert done["grounded"] is True

        from httpx import ASGITransport, AsyncClient

        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://testserver"
        ) as client:
            detail = (
                await client.get(f"/api/v1/sessions/{session_id}", headers=headers)
            ).json()
        roles = [m["role"] for m in detail["messages"]]
        assert roles == ["user", "assistant"]
        assert detail["messages"][1]["interrupted"] is False

    async def test_parallel_streams_on_postgres(
        self, pg_reliability_app, reliability_dsn: str
    ) -> None:  # type: ignore[no-untyped-def]
        app = pg_reliability_app
        headers, session_id = await _register_and_session(app, "pg-concurrent@example.com")

        async def one_chat(i: int) -> list[tuple[str, dict]]:
            return await _chat_frames(
                app, headers, session_id, f"cocoa throughput fixture round {i}"
            )

        results = await asyncio.gather(one_chat(1), one_chat(2), one_chat(3))
        for frames in results:
            assert "done" in [name for name, _ in frames]

        import psycopg

        with psycopg.connect(_raw_dsn(reliability_dsn)) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT COUNT(*), COUNT(DISTINCT id) FROM messages WHERE session_id = %s",
                    (session_id,),
                )
                total, distinct = cur.fetchone()
        assert total == 6, "3 users + 3 assistants"
        assert distinct == 6, "every message id is unique"

    async def test_two_tenants_isolated_on_postgres(
        self, pg_reliability_app, reliability_dsn: str
    ) -> None:  # type: ignore[no-untyped-def]:
        app = pg_reliability_app
        headers_a, session_a = await _register_and_session(app, "pg-tenant-a@example.com")
        headers_b, session_b = await _register_and_session(app, "pg-tenant-b@example.com")

        await asyncio.gather(
            _chat_frames(app, headers_a, session_a, "cocoa throughput fixture"),
            _chat_frames(app, headers_b, session_b, "cocoa throughput fixture"),
        )

        import psycopg

        with psycopg.connect(_raw_dsn(reliability_dsn)) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT tenant_id FROM messages WHERE session_id = %s",
                    (session_a,),
                )
                tenants_a = {row[0] for row in cur.fetchall()}
                cur.execute(
                    "SELECT tenant_id FROM messages WHERE session_id = %s",
                    (session_b,),
                )
                tenants_b = {row[0] for row in cur.fetchall()}
        assert tenants_a and tenants_b
        assert tenants_a.isdisjoint(tenants_b), "tenant ids must never overlap"


async def test_concurrent_quota_reservation_on_postgres(pg_reliability_app) -> None:
    """Exactly one request can consume the last available tenant message."""
    from httpx import ASGITransport, AsyncClient
    from sqlalchemy import select
    from tests.conftest import register_and_login

    from lightworld_ai.billing.plans import DEFAULT_PLAN
    from lightworld_ai.billing.service import daily_usage_for, meter
    from lightworld_ai.models import UserModel

    app = pg_reliability_app
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        headers = await register_and_login(client, "pg-quota-reservation@example.com")
        session_id = (
            await client.post("/api/v1/sessions", headers=headers, json={})
        ).json()["session_id"]
        async with app.state.session_factory() as db:
            user = (
                await db.execute(
                    select(UserModel).where(UserModel.email == "pg-quota-reservation@example.com")
                )
            ).scalar_one()
            tenant_id = user.tenant_id
            await meter(
                db, tenant_id=tenant_id, user_id=user.id,
                quantity=DEFAULT_PLAN.daily_chat_messages - 1,
            )
            await db.commit()
        results = await asyncio.gather(*(
            client.post(
                "/api/v1/chat", headers=headers,
                json={"session_id": session_id, "message": "cocoa fixture"},
            ) for _ in range(2)
        ))
        assert sorted(response.status_code for response in results) == [200, 429]
        async with app.state.session_factory() as db:
            assert await daily_usage_for(db, tenant_id) == DEFAULT_PLAN.daily_chat_messages
