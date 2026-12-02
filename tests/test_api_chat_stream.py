"""Streaming grounded chat API (SSE): citations, grounding, abstention, limits."""
from __future__ import annotations

import json
from collections.abc import AsyncIterator

from tests.conftest import register_and_login


async def _parse_sse(stream: AsyncIterator[bytes]) -> list[tuple[str, dict]]:
    """Parse SSE frames from an httpx streaming response body."""
    buffer = ""
    frames: list[tuple[str, dict]] = []
    async for chunk in stream:
        buffer += chunk.decode("utf-8")
        while "\n\n" in buffer:
            frame, buffer = buffer.split("\n\n", 1)
            event_name = ""
            data = ""
            for line in frame.split("\n"):
                if line.startswith("event: "):
                    event_name = line.removeprefix("event: ").strip()
                elif line.startswith("data: "):
                    data = line.removeprefix("data: ")
            if event_name:
                frames.append((event_name, json.loads(data) if data else {}))
    return frames


async def _chat(client, headers: dict, session_id: str, message: str, **extra):
    payload = {"session_id": session_id, "message": message, **extra}
    async with client.stream(
        "POST",
        "/api/v1/chat",
        json=payload,
        headers=headers,
    ) as response:
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/event-stream")
        return await _parse_sse(response.aiter_bytes())


class TestChatStreamApi:
    async def test_grounded_stream_with_citations(self, client, auth_headers) -> None:  # type: ignore[no-untyped-def]
        session_id = (
            (await client.post("/api/v1/sessions", json={}, headers=auth_headers))
            .json()["session_id"]
        )
        frames = await _chat(
            client, auth_headers, session_id, "What does the fixture say about cocoa throughput?"
        )
        event_names = [name for name, _ in frames]
        assert "delta" in event_names
        assert "citation" in event_names
        assert "error" not in event_names

        done = [data for name, data in frames if name == "done"][0]
        assert done["grounded"] is True
        assert done["provider"] == "deterministic-v1"
        assert len(done["citations"]) >= 1
        citation = done["citations"][0]
        assert citation["synthetic"] is True
        assert citation["license_reference"].startswith("synthetic fixture")
        assert citation["url"].startswith("https://example.invalid/")

        deltas = "".join(data["content"] for name, data in frames if name == "delta")
        assert deltas.strip() == done["content"].strip()

    async def test_answer_and_citations_are_persisted(self, client, auth_headers) -> None:  # type: ignore[no-untyped-def]
        session_id = (
            (await client.post("/api/v1/sessions", json={}, headers=auth_headers))
            .json()["session_id"]
        )
        await _chat(client, auth_headers, session_id, "cocoa throughput fixture")
        detail = (await client.get(f"/api/v1/sessions/{session_id}", headers=auth_headers)).json()
        roles = [m["role"] for m in detail["messages"]]
        assert roles == ["user", "assistant"]
        assistant = detail["messages"][1]
        assert assistant["citations"], "assistant message must persist its citations"
        assert assistant["provider"] == "deterministic-v1"

    async def test_abstention_on_unmatched_question(self, client, auth_headers) -> None:  # type: ignore[no-untyped-def]
        session_id = (
            (await client.post("/api/v1/sessions", json={}, headers=auth_headers))
            .json()["session_id"]
        )
        frames = await _chat(
            client,
            auth_headers,
            session_id,
            "zzzqqq unrelated nothing matches this query",
        )
        done = [data for name, data in frames if name == "done"][0]
        assert done["grounded"] is False
        assert done["citations"] == []
        # D013 correction 1: the evidence-grounded answerability gate now
        # refuses unmatched questions at the PIPELINE level (before the
        # provider) with a named reason, replacing the provider-level
        # abstention for this case; the refusal is platform-authored
        # (grounded=False, no citations) and the evidence frame records
        # the decision.
        assert "no approved" in done["content"].lower()
        evidence = [data for name, data in frames if name == "evidence"]
        assert evidence and evidence[0]["answerable"] is False
        assert evidence[0]["refusal_reason"]

    async def test_chat_requires_authentication(self, client) -> None:  # type: ignore[no-untyped-def]
        resp = await client.post(
            "/api/v1/chat", json={"session_id": "x", "message": "hi"}
        )
        assert resp.status_code == 401

    async def test_chat_on_foreign_session_404(self, client, auth_headers) -> None:  # type: ignore[no-untyped-def]
        foreign_headers = await register_and_login(client, "foreign@example.com")
        foreign_session = (
            await client.post("/api/v1/sessions", json={}, headers=foreign_headers)
        ).json()["session_id"]
        resp = await client.post(
            "/api/v1/chat",
            json={"session_id": foreign_session, "message": "steal?"},
            headers=auth_headers,
        )
        assert resp.status_code == 404

    async def test_rate_limit_enforced(self, client) -> None:  # type: ignore[no-untyped-def]
        from lightworld_ai.config import Settings

        # Build a low-limit client directly against a fresh app instance.
        settings = Settings(
            environment="dev",
            database_url="sqlite+aiosqlite:///:memory:",
            jwt_secret="test-secret-0123456789abcdef-0123456789abcdef",
            chat_rate_limit_per_minute=2,
        )
        from httpx import ASGITransport, AsyncClient

        from lightworld_ai.api.app import create_app
        from lightworld_ai.db import init_dev_tables

        app = create_app(settings)
        await init_dev_tables(app.state.engine)
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://testserver"
        ) as low_limit_client:
            headers = await register_and_login(low_limit_client, "limited@example.com")
            session_id = (
                await low_limit_client.post("/api/v1/sessions", json={}, headers=headers)
            ).json()["session_id"]
            for _ in range(2):
                resp = await low_limit_client.post(
                    "/api/v1/chat",
                    json={"session_id": session_id, "message": "cocoa"},
                    headers=headers,
                )
                assert resp.status_code == 200
            third = await low_limit_client.post(
                "/api/v1/chat",
                json={"session_id": session_id, "message": "cocoa again"},
                headers=headers,
            )
            assert third.status_code == 429
        await app.state.engine.dispose()
