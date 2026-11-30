"""DIRECTIVE 008 Task 7: DISTRIBUTED rate limiting regressions.

The in-memory limiter was the documented per-process placeholder: N
replicas enforced N x the limit. The database-backed window enforces
ONE shared limit across every process and replica, proven here by
running TWO limiter instances (and two full app instances) over the
same durable store.
"""
from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from lightworld_ai.api.rate_limits import (
    DistributedRateLimiter,
    MemoryRateLimiter,
    build_rate_limiter,
)
from lightworld_ai.models import RateLimitHitModel


async def _memory_app_db(tmp_path: Path) -> object:  # type: ignore[no-untyped-def]
    """A minimal async engine + factory over one shared SQLite FILE."""
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

    from lightworld_ai.db import init_dev_tables
    from lightworld_ai.models import Base

    url = f"sqlite+aiosqlite:///{tmp_path}/distributed-limits.db"
    engine = create_async_engine(url)
    await init_dev_tables(engine)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    return engine, factory, Base


class TestDistributedWindow:
    async def test_two_instances_share_one_window(self, tmp_path: Path) -> None:
        """Two limiter objects over the same store = two API processes:
        admissions across BOTH count against ONE window."""
        engine, factory, _base = await _memory_app_db(tmp_path)
        try:
            process_a = DistributedRateLimiter(factory, limit=2)
            process_b = DistributedRateLimiter(factory, limit=2)
            assert await process_a.allow("user-1") is True
            assert await process_b.allow("user-1") is True
            # The third admission - on EITHER instance - is refused.
            assert await process_a.allow("user-1") is False
            assert await process_b.allow("user-1") is False
        finally:
            await engine.dispose()

    async def test_buckets_are_isolated(self, tmp_path: Path) -> None:
        engine, factory, _base = await _memory_app_db(tmp_path)
        try:
            limiter = DistributedRateLimiter(factory, limit=1)
            assert await limiter.allow("tenant-a-user") is True
            assert await limiter.allow("tenant-b-user") is True
            assert await limiter.allow("tenant-a-user") is False
        finally:
            await engine.dispose()

    async def test_expired_hits_are_purged_from_the_window(
        self, tmp_path: Path
    ) -> None:
        engine, factory, _base = await _memory_app_db(tmp_path)
        try:
            # Seed one hit far outside the window (simulated stale row).
            async with factory() as session:
                session.add(
                    RateLimitHitModel(
                        bucket_key="stale-user",
                        occurred_at=datetime.now(UTC) - timedelta(hours=1),
                    )
                )
                await session.commit()
            limiter = DistributedRateLimiter(factory, limit=1)
            assert await limiter.allow("stale-user") is True
            async with factory() as session:
                from sqlalchemy import func, select

                live = (
                    await session.execute(
                        select(func.count()).select_from(RateLimitHitModel).where(
                            RateLimitHitModel.bucket_key == "stale-user"
                        )
                    )
                ).scalar()
                assert int(live or 0) == 1, "stale hit was not purged"
        finally:
            await engine.dispose()

    async def test_unreachable_store_fails_closed(self, tmp_path: Path) -> None:
        engine, factory, _base = await _memory_app_db(tmp_path)
        await engine.dispose()  # simulate the shared store going away
        (tmp_path / "distributed-limits.db").unlink(missing_ok=True)
        limiter = DistributedRateLimiter(factory, limit=5)
        assert await limiter.allow("anyone") is False, (
            "an unreachable shared store must REFUSE, not silently bypass"
        )

    async def test_memory_backend_is_the_labelled_placeholder(self) -> None:
        """The honest contrast: two memory limiters each admit separately
        (the placeholder's documented weakness the backend replaces)."""
        a = MemoryRateLimiter(limit=1)
        b = MemoryRateLimiter(limit=1)
        assert await a.allow("u") is True
        assert await b.allow("u") is True  # NOT shared - by design

    async def test_unknown_backend_refused(self) -> None:
        with pytest.raises(ValueError, match="unknown rate limit backend"):
            build_rate_limiter(None, backend="redis", limit=1)  # type: ignore[arg-type]


class TestDistributedAcrossAppInstances:
    async def test_two_app_instances_enforce_one_chat_limit(
        self, tmp_path: Path
    ) -> None:
        """The full-stack proof: two COMPLETE FastAPI app instances (two
        processes' worth of state) over one shared database enforce a
        single chat-rate window for the same user."""
        from httpx import ASGITransport, AsyncClient
        from tests.conftest import register_and_login

        from lightworld_ai.api.app import create_app
        from lightworld_ai.config import Settings
        from lightworld_ai.db import init_dev_tables

        url = f"sqlite+aiosqlite:///{tmp_path}/two-apps.db"
        settings = Settings(
            environment="dev",
            database_url=url,
            jwt_secret="test-secret-0123456789abcdef-0123456789abcdef",
            chat_rate_limit_per_minute=2,
        )
        app_a = create_app(settings)
        await init_dev_tables(app_a.state.engine)
        # The second app instance mounts over the SAME database URL.
        app_b = create_app(settings)
        try:
            async with AsyncClient(
                transport=ASGITransport(app=app_a), base_url="http://a"
            ) as client_a:
                headers = await register_and_login(client_a, "shared@example.com")
                session_id = (
                    await client_a.post(
                        "/api/v1/sessions", json={}, headers=headers
                    )
                ).json()["session_id"]
                # Two admissions on app A fill the SHARED window.
                for _ in range(2):
                    resp = await client_a.post(
                        "/api/v1/chat",
                        json={"session_id": session_id, "message": "cocoa"},
                        headers=headers,
                    )
                    assert resp.status_code == 200
            # A JWT from app A is valid on app B (same secret); the user
            # authenticates there and hits the SAME exhausted window.
            token = headers["Authorization"]
            async with AsyncClient(
                transport=ASGITransport(app=app_b), base_url="http://b"
            ) as client_b:
                session_id_b = (
                    await client_b.post(
                        "/api/v1/sessions",
                        json={},
                        headers={"Authorization": token},
                    )
                ).json()["session_id"]
                third = await client_b.post(
                    "/api/v1/chat",
                    json={"session_id": session_id_b, "message": "cocoa again"},
                    headers={"Authorization": token},
                )
                assert third.status_code == 429, (
                    "the second app instance did not see the shared window "
                    f"(got {third.status_code})"
                )
        finally:
            await app_a.state.engine.dispose()
            await app_b.state.engine.dispose()
