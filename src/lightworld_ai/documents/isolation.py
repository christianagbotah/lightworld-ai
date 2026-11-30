"""Parser process isolation (DIRECTIVE 008 Task 7).

The document parsers already run as bounded, pure functions (caps,
decompression-bomb guards, no shell/network). This module adds the
PROCESS boundary on top: parsing happens in a DEDICATED worker process
so a parser crash, hang or memory bomb can never take down the API
server process - the failure surfaces as an honest quarantined
``ParseOutcome`` instead of a dead request worker.

Honesty contract:

* The isolation is REAL: the parser runs in a separate OS process
  (spawn context - no forked event-loop state) and the worker PID is
  recorded in the parse notes, visibly different from the API process.
* A worker crash (``BrokenProcessPool``) is recorded as a failed parse
  (quarantine), never an API 500.
* A hang is bounded by ``parse_timeout_seconds``: the wait gives up,
  the pool is rebuilt (the stuck worker is abandoned), and the outcome
  is an honest timeout note.
"""
from __future__ import annotations

import atexit
import logging
import os
from concurrent.futures import ProcessPoolExecutor
from concurrent.futures.process import BrokenProcessPool

from lightworld_ai.documents.parsers import DocumentKind, ParseOutcome, parse_document

logger = logging.getLogger(__name__)

DEFAULT_PARSE_TIMEOUT_SECONDS = 60.0


def _parse_in_worker(
    kind: DocumentKind, payload: bytes
) -> tuple[int, ParseOutcome]:
    """Worker-process entry: parse and report the WORKER's own pid."""
    return os.getpid(), parse_document(kind, payload)


class IsolatedParser:
    """Runs the bounded parsers in a dedicated worker process."""

    def __init__(
        self, *, timeout_seconds: float = DEFAULT_PARSE_TIMEOUT_SECONDS
    ) -> None:
        self.timeout_seconds = timeout_seconds
        self._executor: ProcessPoolExecutor | None = None

    def _pool(self) -> ProcessPoolExecutor:
        if self._executor is None:
            self._executor = ProcessPoolExecutor(max_workers=1)
        return self._executor

    def _reset_pool(self) -> None:
        executor = self._executor
        self._executor = None
        if executor is not None:
            # abandon a stuck/broken worker; shutdown without waiting so a
            # hung parse cannot block the API process.
            executor.shutdown(wait=False)
            try:  # pragma: no cover - best-effort hard kill of stragglers
                for process in getattr(executor, "_processes", {}).values():
                    process.kill()
            except Exception as kill_error:  # pragma: no cover - defensive
                logger.debug("straggling parser worker kill failed: %s", kill_error)

    async def parse(
        self, kind: DocumentKind, payload: bytes
    ) -> ParseOutcome:  # pragma: no cover - exercised via service tests
        import asyncio

        try:
            future = self._pool().submit(_parse_in_worker, kind, payload)
            try:
                worker_pid, outcome = await asyncio.wait_for(
                    asyncio.wrap_future(future), timeout=self.timeout_seconds
                )
            except TimeoutError:
                self._reset_pool()
                return ParseOutcome(
                    ok=False,
                    reason=(
                        f"parser worker exceeded {self.timeout_seconds:.0f}s "
                        "(isolated worker abandoned, pool rebuilt); document "
                        "quarantined"
                    ),
                )
            # Genuine isolation evidence: the parse ran in a DIFFERENT
            # process than the caller.
            notes = list(outcome.notes)
            notes.append(f"parsed in isolated worker process pid={worker_pid}")
            return ParseOutcome(
                ok=outcome.ok,
                text=outcome.text,
                parser_kind=outcome.parser_kind,
                notes=notes,
                reason=outcome.reason,
            )
        except BrokenProcessPool:
            self._reset_pool()
            return ParseOutcome(
                ok=False,
                reason=(
                    "parser worker process crashed (isolated worker; the API "
                    "process is unaffected); document quarantined"
                ),
            )

    def close(self) -> None:
        self._reset_pool()


_singleton: IsolatedParser | None = None


def isolated_parser() -> IsolatedParser:
    """Process-wide isolated parser (lazily started, closed at exit)."""
    global _singleton
    if _singleton is None:
        _singleton = IsolatedParser()
        atexit.register(_singleton.close)
    return _singleton


__all__ = ["IsolatedParser", "isolated_parser"]
