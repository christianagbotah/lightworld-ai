"""Distributed rate limiting (DIRECTIVE 008 Task 7).

The P0 in-memory limiter was a documented placeholder: every API process
kept its own window, so N replicas enforced N x the limit. This module
replaces it with a DURABLE shared store - the application database - so
every process (and every replica behind a load balancer) counts against
the SAME sliding window:

* :class:`DistributedRateLimiter` - the window lives in the
  ``rate_limit_hits`` table. Each decision is one short transaction:
  purge the bucket's expired hits, count the live ones, insert the new
  hit only when under the limit. On PostgreSQL the decision takes a
  per-key transaction-scoped advisory lock, so concurrent processes
  decide serially per bucket (no over-admission races); on SQLite the
  single-writer lock provides the same guarantee for the test tier.
* :class:`MemoryRateLimiter` - the labelled per-process fallback, kept
  for environments that explicitly choose it (or until the table
  exists). It is never silently used as a substitute: the app wires the
  backend from settings, and the distributed backend refuses to operate
  on a missing table rather than degrading to memory silently.

Fail-closed posture: if the shared store is unreachable the limiter
REFUSES the request (returns False) - availability of the quota gate
is treated as part of the security property, never bypassed.
"""
from __future__ import annotations

import time
from datetime import UTC, datetime, timedelta
from typing import Protocol

from sqlalchemy import delete, func, select, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from lightworld_ai.models import RateLimitHitModel


class RateLimitBackend(Protocol):
    """The limiter contract shared by every backend."""

    limit: int
    window_seconds: float

    async def allow(self, key: str) -> bool: ...  # pragma: no cover


class MemoryRateLimiter:
    """The labelled per-process limiter (explicit opt-in only)."""

    def __init__(self, *, limit: int, window_seconds: float = 60.0) -> None:
        self.limit = limit
        self.window_seconds = window_seconds
        self._hits: dict[str, list[float]] = {}

    async def allow(self, key: str) -> bool:
        now = time.monotonic()
        window_start = now - self.window_seconds
        recent = [t for t in self._hits.get(key, []) if t > window_start]
        if len(recent) >= self.limit:
            self._hits[key] = recent
            return False
        recent.append(now)
        self._hits[key] = recent
        return True

    def reset(self) -> None:
        self._hits.clear()


class DistributedRateLimiter:
    """Database-backed sliding window shared by every API process."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        *,
        limit: int,
        window_seconds: float = 60.0,
    ) -> None:
        self._factory = session_factory
        self.limit = limit
        self.window_seconds = window_seconds

    async def reset(self) -> None:
        """Purge the shared window (operator reset / test seam)."""
        async with self._factory() as session:
            async with session.begin():
                await session.execute(delete(RateLimitHitModel))

    async def allow(self, key: str) -> bool:
        now = datetime.now(UTC)
        cutoff = now - timedelta(seconds=self.window_seconds)
        try:
            async with self._factory() as session:
                async with session.begin():
                    bind = session.get_bind()
                    if bind.dialect.name == "postgresql":
                        # Serialize concurrent decisions per bucket: the
                        # transaction-scoped advisory lock makes the
                        # count-then-insert decision atomic across every
                        # process and replica.
                        await session.execute(
                            text("SELECT pg_advisory_xact_lock(hashtext(:key))"),
                            {"key": key},
                        )
                    # Purge this bucket's expired hits (bounded storage).
                    await session.execute(
                        delete(RateLimitHitModel).where(
                            RateLimitHitModel.bucket_key == key,
                            RateLimitHitModel.occurred_at <= cutoff,
                        )
                    )
                    live = (
                        await session.execute(
                            select(func.count()).select_from(RateLimitHitModel).where(
                                RateLimitHitModel.bucket_key == key
                            )
                        )
                    ).scalar()
                    if live is not None and int(live) >= self.limit:
                        return False
                    session.add(
                        RateLimitHitModel(bucket_key=key, occurred_at=now)
                    )
                    return True
        except SQLAlchemyError:
            # Fail-closed: an unreachable shared store is a refusal, never
            # a silent bypass of the quota gate.
            return False


def build_rate_limiter(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    backend: str,
    limit: int,
    window_seconds: float = 60.0,
) -> RateLimitBackend:
    """Wire the configured backend (fail-closed on unknown values).

    Construction is synchronous on purpose: ``create_app`` wires it; the
    distributed backend only touches the shared store per decision.
    """
    if backend == "memory":
        return MemoryRateLimiter(limit=limit, window_seconds=window_seconds)
    if backend == "distributed":
        return DistributedRateLimiter(
            session_factory, limit=limit, window_seconds=window_seconds
        )
    raise ValueError(
        f"unknown rate limit backend {backend!r} (expected 'memory' or 'distributed')"
    )


__all__ = [
    "DistributedRateLimiter",
    "MemoryRateLimiter",
    "RateLimitBackend",
    "build_rate_limiter",
]
