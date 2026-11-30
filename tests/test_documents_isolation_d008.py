"""DIRECTIVE 008 Task 7: parser PROCESS isolation regressions.

The document parsers run in a DEDICATED worker process (spawn context):
a parser crash, hang or memory bomb can never take down the API server
process. The isolation is proven genuinely - the parse notes carry the
worker's OS pid, which must differ from the calling (API) process.
"""
from __future__ import annotations

import os
from pathlib import Path

from lightworld_ai.documents.isolation import IsolatedParser
from lightworld_ai.documents.parsers import DocumentKind


def _worker_pid_from_notes(notes: list[str]) -> int:
    for note in notes:
        marker = "parsed in isolated worker process pid="
        if marker in note:
            return int(note.split(marker)[1])
    raise AssertionError(f"no isolation pid note in {notes}")


class TestIsolatedParser:
    async def test_parse_runs_in_a_genuinely_separate_process(self) -> None:
        parser = IsolatedParser(timeout_seconds=30)
        outcome = await parser.parse(DocumentKind.TEXT, b"hello world")
        assert outcome.ok
        worker_pid = _worker_pid_from_notes(list(outcome.notes))
        assert worker_pid != os.getpid(), (
            f"parser ran in the SAME process as the caller ({worker_pid}); "
            "process isolation is not real"
        )

    async def test_parse_outcome_preserved_across_the_boundary(self) -> None:
        parser = IsolatedParser(timeout_seconds=30)
        outcome = await parser.parse(DocumentKind.TEXT, b"genuine text")
        assert outcome.ok
        assert outcome.text == "genuine text"
        assert outcome.parser_kind

    async def test_failed_parse_is_an_outcome_not_an_exception(self) -> None:
        parser = IsolatedParser(timeout_seconds=30)
        # A corrupt payload (claimed to be PDF) yields ok=False through the
        # worker boundary - the caller never sees an exception.
        # A corrupt payload (claimed to be PDF) yields ok=False through
        # the worker boundary - the caller never sees an exception.
        kind = DocumentKind.PDF
        outcome = await parser.parse(kind, b"not a pdf at all")
        assert outcome.ok is False
        assert outcome.reason

    async def test_timeout_is_bounded_and_honest(self) -> None:
        parser = IsolatedParser(timeout_seconds=0.0)
        outcome = await parser.parse(DocumentKind.TEXT, b"payload")
        assert outcome.ok is False
        assert "exceeded" in outcome.reason or "abandoned" in outcome.reason


class TestIngestionUsesIsolatedParser:
    async def test_uploaded_document_records_worker_pid(
        self, app  # type: ignore[no-untyped-def]
    ) -> None:
        """The REAL ingestion pipeline records the isolated worker pid in
        the document's parse notes (genuine process-boundary evidence)."""
        from httpx import ASGITransport, AsyncClient
        from tests.conftest import register_and_login

        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://testserver"
        ) as client:
            headers = await register_and_login(
                client, "iso-worker@example.com"
            )
            me = (await client.get("/api/v1/auth/me", headers=headers)).json()
            tenant_id = str(me["tenant_id"])

        factory = app.state.session_factory
        async with factory() as session:
            from lightworld_ai.documents.service import ingest_document
            from lightworld_ai.documents.validation import NoneScanner

            document = await ingest_document(
                session,
                payload=b"isolated parse target",
                filename="isolation.txt",
                tenant_id=tenant_id,
                uploader_id=str(me["user_id"]),
                uploader_email="iso-worker@example.com",
                storage_root=Path(str(app.state.settings.documents_storage_root)),
                max_bytes=1024 * 1024,
                scanner=NoneScanner(),
                allow_unscanned=True,
            )
            await session.rollback()
        notes = list(document.parse_notes or [])
        assert any("isolated worker process pid=" in note for note in notes), notes
        assert document.status != "parse_failed"
