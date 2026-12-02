"""P0-B streaming chat reliability regression tests.

Covers:
  * the assistant message is committed BEFORE the done event (persistence
    failure produces an error event and NO done event);
  * internal exception details never reach the client;
  * client disconnect mid-stream -> rollback + interrupted marker message +
    audit event, and no done event;
  * concurrency: parallel streams persist correctly and stay isolated;
  * history window uses the LATEST messages, not the oldest 20.
"""
from __future__ import annotations

import asyncio
import json
import os
import tempfile

from httpx import ASGITransport, AsyncClient
from tests.conftest import register_and_login

from lightworld_ai.api.app import create_app
from lightworld_ai.config import Settings
from lightworld_ai.db import init_dev_tables
from lightworld_ai.gateway.base import (
    ChatProvider,
    DeltaEvent,
    RetrievedChunk,
)
from lightworld_ai.knowledge.registry import seed_synthetic_fixtures

TEST_JWT = "test-secret-0123456789abcdef-0123456789abcdef"

# Temp directory for per-test SQLite files (concurrency-safe, unlike
# :memory: where pooled connections see separate databases).
_TMP_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".tmp-db")
os.makedirs(_TMP_DIR, exist_ok=True)


def _temp_database_url() -> str:
    fd, path = tempfile.mkstemp(suffix=".db", dir=_TMP_DIR)
    os.close(fd)
    os.remove(path)  # SQLAlchemy will create the file itself
    return f"sqlite+aiosqlite:///{path}"


def _cleanup_database(database_url: str) -> None:
    path = database_url.removeprefix("sqlite+aiosqlite:///")
    if path.startswith(":memory:"):
        return
    for suffix in ("", "-wal", "-shm"):
        try:
            os.remove(path + suffix)
        except OSError:
            pass


async def _make_app() -> tuple:  # type: ignore[no-untyped-def]
    database_url = _temp_database_url()
    settings = Settings(
        environment="dev",
        database_url=database_url,
        jwt_secret=TEST_JWT,
        chat_rate_limit_per_minute=100,
    )
    app = create_app(settings)
    await init_dev_tables(app.state.engine)
    factory = app.state.session_factory
    async with factory() as session:
        await seed_synthetic_fixtures(session)
        await session.commit()
    return app, database_url


async def _dispose(app, database_url: str) -> None:  # type: ignore[no-untyped-def]
    await app.state.engine.dispose()
    _cleanup_database(database_url)


async def _client(app) -> AsyncClient:  # type: ignore[no-untyped-def]
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver")


async def _parse_frames(iterable) -> list[tuple[str, dict]]:  # type: ignore[no-untyped-def]
    buffer = ""
    frames: list[tuple[str, dict]] = []
    async for chunk in iterable:
        buffer += chunk.decode("utf-8")
        while "\n\n" in buffer:
            frame, buffer = buffer.split("\n\n", 1)
            name = ""
            data = ""
            for line in frame.split("\n"):
                if line.startswith("event: "):
                    name = line.removeprefix("event: ").strip()
                elif line.startswith("data: "):
                    data = line.removeprefix("data: ")
            if name:
                frames.append((name, json.loads(data) if data else {}))
    return frames


async def _chat_collect(client: AsyncClient, headers: dict, session_id: str, message: str):  # type: ignore[no-untyped-def]
    async with client.stream(
        "POST",
        "/api/v1/chat",
        json={"session_id": session_id, "message": message},
        headers=headers,
    ) as response:
        assert response.status_code == 200
        return await _parse_frames(response.aiter_bytes())


async def _new_session(client: AsyncClient, headers: dict) -> str:  # type: ignore[no-untyped-def]
    return (
        await client.post("/api/v1/sessions", json={}, headers=headers)
    ).json()["session_id"]


class TestPersistenceBeforeDone:
    async def test_persistence_failure_yields_error_and_no_done(self) -> None:
        app, _db_url = await _make_app()
        async with await _client(app) as client:
            headers = await register_and_login(client, "persist-fail@example.com")
            session_id = await _new_session(client, headers)

            real_factory = app.state.session_factory
            calls = {"count": 0}

            def poisoned_factory():  # type: ignore[no-untyped-def]
                session = real_factory()
                calls["count"] += 1
                # Session #2 is the dedicated stream session (session #1 is
                # the request-scoped one that persisted the user message).
                if calls["count"] == 2:
                    async def failing_commit() -> None:
                        raise RuntimeError("simulated persistence failure: DISK-ERROR-42")

                    session.commit = failing_commit  # type: ignore[method-assign]
                return session

            app.state.session_factory = poisoned_factory
            try:
                frames = await _chat_collect(
                    client, headers, session_id, "cocoa throughput fixture"
                )
            finally:
                app.state.session_factory = real_factory

            names = [name for name, _ in frames]
            assert "done" not in names, "done must not be emitted when persistence fails"
            assert "error" in names
            error_detail = [data for name, data in frames if name == "error"][0]["detail"]
            assert "DISK-ERROR-42" not in error_detail
            assert "simulated persistence failure" not in error_detail
            assert "internal" in error_detail.lower() or "service" in error_detail.lower()

            # The user message was persisted; the assistant message was not.
            detail = (
                await client.get(f"/api/v1/sessions/{session_id}", headers=headers)
            ).json()
            roles = [m["role"] for m in detail["messages"]]
            assert roles == ["user"]
        await _dispose(app, _db_url)

    async def test_done_follows_successful_persistence(self) -> None:
        app, _db_url = await _make_app()
        async with await _client(app) as client:
            headers = await register_and_login(client, "persist-ok@example.com")
            session_id = await _new_session(client, headers)
            frames = await _chat_collect(
                client, headers, session_id, "cocoa throughput fixture"
            )
            names = [name for name, _ in frames]
            assert names[-1] in {"done", "notice"}
            assert "done" in names
            detail = (
                await client.get(f"/api/v1/sessions/{session_id}", headers=headers)
            ).json()
            roles = [m["role"] for m in detail["messages"]]
            assert roles == ["user", "assistant"]
            assistant = detail["messages"][1]
            assert assistant["interrupted"] is False
        await _dispose(app, _db_url)


class TestNoInternalDetailsLeak:
    async def test_provider_exception_yields_generic_error_only(self) -> None:
        app, _db_url = await _make_app()

        class ExplodingProvider(ChatProvider):
            name = "exploding"

            async def generate(
                self, question: str, context: list[RetrievedChunk], history: list[tuple[str, str]]
            ):
                yield DeltaEvent(content="partial ")
                raise RuntimeError("SecretInternalTraceback: DO NOT LEAK /var/keys")

        app.state.chat_provider = ExplodingProvider()
        async with await _client(app) as client:
            headers = await register_and_login(client, "explode@example.com")
            session_id = await _new_session(client, headers)
            # D013 evidence gate: a fixture-relevant question keeps the
            # provider on the answering path so its failure modes are
            # genuinely exercised (the gate itself refuses no-evidence
            # questions before any provider call).
            frames = await _chat_collect(
                client, headers, session_id, "What is the sample cocoa throughput?"
            )
            names = [name for name, _ in frames]
            assert "error" in names
            assert "done" not in names
            blob = json.dumps(frames)
            assert "SecretInternalTraceback" not in blob
            assert "DO NOT LEAK" not in blob
        await _dispose(app, _db_url)


class TestClientDisconnect:
    async def test_interrupted_stream_persists_marker_and_audits(self) -> None:
        app, _db_url = await _make_app()
        async with await _client(app) as client:
            headers = await register_and_login(client, "disconnect@example.com")
            session_id = await _new_session(client, headers)

        # Drive the ASGI app directly and disconnect after the first body
        # chunk: Starlette cancels the response generator, which must leave
        # an interrupted marker message and an audit event, and never a
        # completed assistant message.
        token = headers["Authorization"].removeprefix("Bearer ")
        payload = json.dumps(
            {"session_id": session_id, "message": "cocoa throughput fixture"}
        ).encode()

        raw_headers = [
            (b"authorization", f"Bearer {token}".encode()),
            (b"content-type", b"application/json"),
            (b"content-length", str(len(payload)).encode()),
        ]
        scope = {
            "type": "http",
            "asgi": {"version": "3.0"},
            "http_version": "1.1",
            "method": "POST",
            "scheme": "http",
            "path": "/api/v1/chat",
            "raw_path": b"/api/v1/chat",
            "query_string": b"",
            "headers": raw_headers,
            "client": ("127.0.0.1", 12345),
            "server": ("testserver", 80),
        }
        received_body = {"type": "http.request", "body": payload, "more_body": False}
        state = {"n": 0, "disconnect_after_start": False}

        async def receive() -> dict:
            state["n"] += 1
            if state["n"] == 1:
                return received_body
            # After the request body: signal the client went away.
            state["disconnect_after_start"] = True
            return {"type": "http.disconnect"}

        sent: list[dict] = []

        async def send(message: dict) -> None:
            # Record every frame; the disconnect arrives through receive(),
            # which Starlette's disconnect listener turns into cancellation.
            sent.append(message)

        await app(scope, receive, send)  # type: ignore[operator, arg-type]
        # Dispose the request engine: the cancellation wedged pooled SQLite
        # connections that can still hold file locks, and the dedicated
        # marker engine then completes once those are gone (PostgreSQL has
        # no such single-file lock pathology).
        await app.state.engine.dispose()
        # Give the background marker persistence a moment to land.
        await asyncio.sleep(0.3)

        from sqlalchemy import select

        from lightworld_ai.models import AuditEventModel, MessageModel

        factory = app.state.session_factory
        async with factory() as db:
            messages = (
                await db.execute(
                    select(MessageModel).where(MessageModel.session_id == session_id)
                )
            ).scalars().all()
            roles = [m.role for m in messages]
            assert roles == ["user", "assistant"], roles
            assistant = [m for m in messages if m.role == "assistant"][0]
            assert assistant.interrupted is True
            assert assistant.grounded is False
            assert assistant.provider == "deterministic-v1"
            assert assistant.citations == []

            audit = (
                await db.execute(
                    select(AuditEventModel).where(
                        AuditEventModel.action == "chat.interrupted"
                    )
                )
            ).scalars().all()
            assert audit, "chat.interrupted audit event must be recorded"
            assert audit[-1].detail["session_id"] == session_id

        # No done frame was ever sent to the dying client.
        body_frames = b"".join(
            m.get("body", b"") for m in sent if m["type"] == "http.response.body"
        )
        assert b"event: done" not in body_frames
        await _dispose(app, _db_url)


class TestConcurrency:
    async def test_parallel_streams_persist_without_cross_contamination(self) -> None:
        app, _db_url = await _make_app()
        async with await _client(app) as client:
            headers = await register_and_login(client, "concurrent@example.com")
            session_id = await _new_session(client, headers)

            async def one_chat(i: int) -> list[tuple[str, dict]]:
                return await _chat_collect(
                    client, headers, session_id, f"cocoa throughput fixture round {i}"
                )

            results = await asyncio.gather(one_chat(1), one_chat(2), one_chat(3))
            for frames in results:
                assert "done" in [name for name, _ in frames]
                done = [data for name, data in frames if name == "done"][0]
                assert done["grounded"] is True

            detail = (
                await client.get(f"/api/v1/sessions/{session_id}", headers=headers)
            ).json()
            messages = detail["messages"]
            assert len(messages) == 6
            roles = sorted(m["role"] for m in messages)
            assert roles == ["assistant", "assistant", "assistant", "user", "user", "user"]
            message_ids = [m["message_id"] for m in messages]
            assert len(set(message_ids)) == 6
            # Every persisted assistant message is complete (not interrupted).
            for m in messages:
                if m["role"] == "assistant":
                    assert m["interrupted"] is False
                    assert m["grounded"] is True
        await _dispose(app, _db_url)

    async def test_parallel_streams_different_tenants_are_isolated(self) -> None:
        app, _db_url = await _make_app()
        async with await _client(app) as client:
            headers_a = await register_and_login(client, "tenant-a@example.com")
            headers_b = await register_and_login(client, "tenant-b@example.com")
            session_a = await _new_session(client, headers_a)
            session_b = await _new_session(client, headers_b)

            async def chat(headers: dict, session_id: str) -> list[tuple[str, dict]]:
                return await _chat_collect(
                    client, headers, session_id, "cocoa throughput fixture"
                )

            await asyncio.gather(
                chat(headers_a, session_a), chat(headers_b, session_b)
            )
            detail_a = (
                await client.get(f"/api/v1/sessions/{session_a}", headers=headers_a)
            ).json()
            detail_b = (
                await client.get(f"/api/v1/sessions/{session_b}", headers=headers_b)
            ).json()
            assert [m["role"] for m in detail_a["messages"]] == ["user", "assistant"]
            assert [m["role"] for m in detail_b["messages"]] == ["user", "assistant"]
        await _dispose(app, _db_url)


class TestLatestHistoryWindow:
    async def test_provider_receives_latest_twenty_in_order(self) -> None:
        app, _db_url = await _make_app()
        async with await _client(app) as client:
            headers = await register_and_login(client, "history@example.com")
            session_id = await _new_session(client, headers)

            # Seed 30 messages with STRICTLY INCREASING timestamps (created_at
            # is the ordering key for the history window).
            import uuid as uuid_mod
            from datetime import UTC, datetime, timedelta

            from lightworld_ai.models import MessageModel

            tenant_id = (
                (await client.get("/api/v1/auth/me", headers=headers)).json()["tenant_id"]
            )
            base = datetime(2026, 1, 1, tzinfo=UTC)
            factory = app.state.session_factory
            async with factory() as db:
                for i in range(30):
                    db.add(
                        MessageModel(
                            id=str(uuid_mod.uuid4()),
                            session_id=session_id,
                            tenant_id=tenant_id,
                            role="user" if i % 2 == 0 else "assistant",
                            content=f"seed message {i}",
                            created_at=base + timedelta(seconds=i),
                        )
                    )
                await db.commit()

            captured: dict[str, object] = {}

            real_provider = app.state.chat_provider

            class RecordingProvider(ChatProvider):
                name = "recording"

                async def generate(
                    self,
                    question: str,
                    context: list[RetrievedChunk],
                    history: list[tuple[str, str]],
                ):
                    captured["history"] = list(history)
                    async for event in real_provider.generate(
                        question=question, context=context, history=history
                    ):
                        yield event

            app.state.chat_provider = RecordingProvider()
            try:
                frames = await _chat_collect(
                    client, headers, session_id, "cocoa throughput fixture"
                )
            finally:
                app.state.chat_provider = real_provider
            assert "done" in [name for name, _ in frames]

            history = captured["history"]
            assert len(history) == 20
            contents = [content for _role, content in history]
            # The LATEST 20 of the 30 seeded messages, chronological order.
            assert contents[0] == "seed message 10"
            assert contents[-1] == "seed message 29"
            assert contents == [f"seed message {i}" for i in range(10, 30)]
        await _dispose(app, _db_url)


class TestProviderContractViolation:
    async def test_provider_without_done_event_gets_generic_error(self) -> None:
        app, _db_url = await _make_app()

        class NoDoneProvider(ChatProvider):
            name = "no-done"

            async def generate(
                self,
                question: str,
                context: list[RetrievedChunk],
                history: list[tuple[str, str]],
            ):
                yield DeltaEvent(content="stream without terminal event")

        app.state.chat_provider = NoDoneProvider()
        async with await _client(app) as client:
            headers = await register_and_login(client, "nodone@example.com")
            session_id = await _new_session(client, headers)
            # D013 evidence gate: fixture-relevant question so the provider
            # contract violation path is genuinely reached.
            frames = await _chat_collect(
                client, headers, session_id, "What is the sample cocoa throughput?"
            )
            names = [name for name, _ in frames]
            assert "error" in names
            assert "done" not in names
        await _dispose(app, _db_url)
