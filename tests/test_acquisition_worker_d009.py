"""DIRECTIVE 009 Task 2 completion: the approved-source acquisition
worker, scheduling, retries, freshness monitoring, safe network access,
document parsing, provenance, human review and ingestion verification.

The tests never touch the real network: the safe fetcher's SSRF
re-validation is exercised through monkeypatched resolution, and the
worker loop runs against an in-memory database with a scripted fake
fetcher. The DEFAULT fetcher still refuses (no external fetching
capability is active on this deployment).
"""
from __future__ import annotations

import hashlib
import socket
import ssl
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select
from tests.test_knowledge_engine_d009 import _make_source

from lightworld_ai.knowledge.acquisition import RefusingFetcher
from lightworld_ai.knowledge.acquisition_worker import (
    AcquisitionWorker,
    AcquisitionWorkerError,
    FetchedDocument,
    SafeNetworkFetcher,
    TransientFetchError,
)
from lightworld_ai.models import (
    AuditEventModel,
    IngestionEventModel,
    SourceChunkModel,
    SourceModel,
)

HOST = "documents.moe.example"

DOC_ONE = (
    "The ministry published the first revision of the guidance covering "
    "teacher deployment to rural districts across the regions."
)
DOC_TWO = (
    "The ministry published the second revision of the guidance covering "
    "teacher deployment to rural districts across the regions."
)


class ScriptedFetcher:
    """A deterministic in-test fetcher: no network, scripted documents."""

    name = "scripted-test-fetcher"

    def __init__(self, documents: dict[str, str]) -> None:
        self._documents = dict(documents)
        self.calls: list[str] = []

    def fetch(self, url: str) -> FetchedDocument:
        self.calls.append(url)
        document = self._documents.get(url)
        if document is None:
            raise TransientFetchError(f"no scripted document for {url}")
        raw = document.encode("utf-8")
        return FetchedDocument(
            raw=raw,
            sha256=hashlib.sha256(raw).hexdigest(),
            content_type="text/plain",
            status_code=200,
        )


async def _approved_source(session, source_id: str, url: str) -> SourceModel:  # type: ignore[no-untyped-def]
    source = await _make_source(session, source_id)
    source.status = "approved"
    source.approved_uses = ["retrieval"]
    source.url = url
    source.license_reference = "test-license-1"
    source.reviewer = "reviewer@lightworld.local"
    await session.flush()
    return source


def _url(path: str = "/doc") -> str:
    return f"https://{HOST}{path}"


class TestSafeNetworkFetcher:
    def test_resolved_private_addresses_are_refused(self) -> None:
        """Connect-time SSRF guard: a hostname that resolves into a
        banned network can never be dialled."""
        fetcher = SafeNetworkFetcher()

        def fake_resolve(host: str, port: int, type: int = 0):
            return [
                (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("10.1.2.3", 443)),
                (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", 443)),
            ]

        monkeypatched = pytest.MonkeyPatch()
        monkeypatched.setattr(socket, "getaddrinfo", fake_resolve)
        try:
            with pytest.raises(AcquisitionWorkerError, match="refuses"):
                fetcher.fetch(_url())
        finally:
            monkeypatched.undo()

    def test_all_private_resolution_mix_passes_public_only(self) -> None:
        """Mixed resolution: public candidates survive the guard."""
        fetcher = SafeNetworkFetcher()
        seen: list[tuple] = []

        def fake_resolve(host: str, port: int, type: int = 0):
            return [
                (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("192.168.0.9", 443)),
                (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("203.0.113.25", 443)),
            ]

        class FakeResponse:
            def __init__(self) -> None:
                self.status = 200
                self.headers = {"Content-Type": "text/plain"}

            def begin(self) -> None:
                pass

            def read(self, limit: int = -1) -> bytes:
                return b"ok"

        class FakeSocket:
            def sendall(self, data: bytes) -> None:
                pass

            def close(self) -> None:
                pass

        class FakeTlsContext:
            def wrap_socket(self, sock, server_hostname=None):
                return sock

        def fake_connect(sockaddr, timeout=None):
            seen.append(sockaddr)
            return FakeSocket()

        monkeypatched = pytest.MonkeyPatch()
        monkeypatched.setattr(socket, "getaddrinfo", fake_resolve)
        monkeypatched.setattr(socket, "create_connection", fake_connect)
        monkeypatched.setattr(
            "http.client.HTTPResponse", lambda *a, **k: FakeResponse()
        )
        monkeypatched.setattr(
            ssl, "create_default_context", lambda: FakeTlsContext()
        )
        try:
            document = fetcher.fetch(_url())
        finally:
            monkeypatched.undo()
        # Only the PUBLIC address was dialled.
        assert seen == [("203.0.113.25", 443)]
        assert document.status_code == 200
        assert document.content_type == "text/plain"

    def test_unsupported_content_type_refused_before_read(self) -> None:
        fetcher = SafeNetworkFetcher()

        def fake_resolve(host: str, port: int, type: int = 0):
            return [
                (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("203.0.113.25", 443)),
            ]

        class FakeResponse:
            def __init__(self) -> None:
                self.status = 200
                self.headers = {"Content-Type": "application/pdf"}

            def begin(self) -> None:
                pass

            def read(self, limit: int = -1) -> bytes:
                raise AssertionError("body must not be read after refusal")

        class FakeSocket:
            def sendall(self, data: bytes) -> None:
                pass

            def close(self) -> None:
                pass

        class FakeTlsContext:
            def wrap_socket(self, sock, server_hostname=None):
                return sock

        monkeypatched = pytest.MonkeyPatch()
        monkeypatched.setattr(socket, "getaddrinfo", fake_resolve)
        monkeypatched.setattr(
            socket, "create_connection", lambda sockaddr, timeout=None: FakeSocket()
        )
        monkeypatched.setattr(
            "http.client.HTTPResponse", lambda *a, **k: FakeResponse()
        )
        monkeypatched.setattr(
            ssl, "create_default_context", lambda: FakeTlsContext()
        )
        try:
            with pytest.raises(AcquisitionWorkerError, match="binary"):
                fetcher.fetch(_url())
        finally:
            monkeypatched.undo()


class TestAcquisitionWorkerLoop:
    async def test_full_loop_ingests_verifies_and_awaits_review(self, app) -> None:  # type: ignore[no-untyped-def]
        """fetch -> hash -> parse -> ingest -> verify: the real chain."""
        factory = app.state.session_factory
        fetcher = ScriptedFetcher({_url(): DOC_ONE})
        worker = AcquisitionWorker(fetcher=fetcher)
        async with factory() as session:
            source = await _approved_source(session, "src-acq-1", _url())
            await worker.submit(
                source_id=source.source_id,
                target_url=_url(),
                scope="test",
                justification="refresh",
                requested_by="operator@lightworld.local",
                session=session,
            )
            outcomes = await worker.run_once(session)
            await session.commit()
        assert len(outcomes) == 1
        outcome = outcomes[0]
        assert outcome.status == "ingested"
        raw_sha = hashlib.sha256(DOC_ONE.encode("utf-8")).hexdigest()
        assert outcome.fetched_sha256 == raw_sha
        assert outcome.chunk_count > 0
        # Verification proves the persisted state is genuine...
        assert outcome.verification is not None
        assert outcome.verification.ok is True
        assert all(
            outcome.verification.checks[k]
            for k in (
                "content-hash-bound",
                "indexed-chunks",
                "provenance-event",
                "freshness-stamped",
            )
        )
        # ...and the human review gate stays fail-closed (never
        # auto-approved by the worker).
        assert outcome.verification.pending_human_review is True
        assert outcome.verification.serving_allowed is False
        assert "awaiting human content review" in outcome.detail

        async with factory() as session:
            source = await session.get(SourceModel, "src-acq-1")
            assert source.ingested_sha256 == raw_sha
            assert source.refreshed_at is not None
            events = (
                (
                    await session.execute(
                        select(IngestionEventModel).where(
                            IngestionEventModel.source_id == "src-acq-1"
                        )
                    )
                )
                .scalars()
                .all()
            )
            assert any(e.content_sha256 == raw_sha for e in events)

    async def test_identical_fetch_is_a_noop(self, app) -> None:  # type: ignore[no-untyped-def]
        factory = app.state.session_factory
        fetcher = ScriptedFetcher({_url(): DOC_ONE})
        worker = AcquisitionWorker(fetcher=fetcher)
        async with factory() as session:
            source = await _approved_source(session, "src-acq-2", _url())
            await worker.submit(
                source_id=source.source_id,
                target_url=_url(),
                scope="test",
                justification="refresh",
                requested_by="operator@lightworld.local",
                session=session,
            )
            await worker.run_once(session)
            await session.commit()
        async with factory() as session:
            await worker.submit(
                source_id="src-acq-2",
                target_url=_url(),
                scope="test",
                justification="refresh",
                requested_by="operator@lightworld.local",
                session=session,
            )
            second = await worker.run_once(session)
            await session.commit()
        assert second[0].status == "unchanged"
        assert second[0].detail.startswith("fetched content hash equals")

    async def test_transient_failures_retry_with_backoff_then_terminal(self, app) -> None:  # type: ignore[no-untyped-def]
        factory = app.state.session_factory
        fetcher = ScriptedFetcher({})  # every fetch raises TransientFetchError
        worker = AcquisitionWorker(fetcher=fetcher, max_attempts=3)
        async with factory() as session:
            source = await _approved_source(session, "src-acq-3", _url())
            await worker.submit(
                source_id=source.source_id,
                target_url=_url(),
                scope="test",
                justification="refresh",
                requested_by="operator@lightworld.local",
                session=session,
            )
            first = await worker.run_once(session)
            assert first[0].status == "retry-scheduled"
            assert "attempt 1/3" in first[0].detail
            assert worker.pending() == [("src-acq-3", _url())]
            second = await worker.run_once(session)
            assert second[0].status == "retry-scheduled"
            assert "attempt 2/3" in second[0].detail
            third = await worker.run_once(session)
            await session.commit()
        assert third[0].status == "failed"
        assert "fetch failed after 3 attempt(s)" in third[0].detail
        assert worker.pending() == []  # terminal: the queue drains

    async def test_permission_failures_are_terminal_not_retried(self, app) -> None:  # type: ignore[no-untyped-def]
        factory = app.state.session_factory
        # A fetcher wired to REFUSE (the deployment default): the
        # failure is terminal immediately - permission/config refusals
        # are never retried.
        worker = AcquisitionWorker(fetcher=RefusingFetcher())
        async with factory() as session:
            source = await _approved_source(session, "src-acq-4", _url())
            await worker.submit(
                source_id=source.source_id,
                target_url=_url(),
                scope="test",
                justification="refresh",
                requested_by="operator@lightworld.local",
                session=session,
            )
            outcomes = await worker.run_once(session)
            await session.commit()
        assert outcomes[0].status == "failed"
        assert "no approved acquisition fetcher is wired" in outcomes[0].detail
        assert worker.pending() == []

    async def test_gate_rerun_catches_revoked_source_between_beats(self, app) -> None:  # type: ignore[no-untyped-def]
        """Approval revoked AFTER submission: the execution-time gate
        re-run refuses the fetch (never trusting submission state)."""
        factory = app.state.session_factory
        fetcher = ScriptedFetcher({_url(): DOC_ONE})
        worker = AcquisitionWorker(fetcher=fetcher)
        async with factory() as session:
            source = await _approved_source(session, "src-acq-5", _url())
            await worker.submit(
                source_id=source.source_id,
                target_url=_url(),
                scope="test",
                justification="refresh",
                requested_by="operator@lightworld.local",
                session=session,
            )
            # Revoke the license approval between submission and beat.
            source.status = "denied"
            await session.flush()
            outcomes = await worker.run_once(session)
            await session.commit()
        assert outcomes[0].status == "refused"
        assert "not approved" in outcomes[0].detail
        assert fetcher.calls == []  # nothing was ever fetched

    async def test_off_domain_submission_refused(self, app) -> None:  # type: ignore[no-untyped-def]
        factory = app.state.session_factory
        worker = AcquisitionWorker(fetcher=ScriptedFetcher({}))
        async with factory() as session:
            source = await _approved_source(session, "src-acq-6", _url())
            with pytest.raises(Exception, match="does not match"):
                await worker.submit(
                    source_id=source.source_id,
                    target_url="https://evil.example.net/doc",
                    scope="test",
                    justification="refresh",
                    requested_by="operator@lightworld.local",
                    session=session,
                )


class TestFreshnessMonitoring:
    async def test_due_refreshes_schedule_stale_and_never_refreshed(self, app) -> None:  # type: ignore[no-untyped-def]
        factory = app.state.session_factory
        worker = AcquisitionWorker(fetcher=ScriptedFetcher({_url(): DOC_TWO}))
        stale_date = datetime.now(UTC) - timedelta(days=400)
        async with factory() as session:
            stale = await _approved_source(session, "src-fresh-1", _url())
            stale.refreshed_at = stale_date
            fresh = await _approved_source(session, "src-fresh-2", _url())
            fresh.refreshed_at = datetime.now(UTC) - timedelta(days=5)
            never = await _approved_source(session, "src-fresh-3", _url())
            never.refreshed_at = None
            await session.flush()
            due = await worker.due_refreshes(session)
            due_ids = {source.source_id for source, _label in due}
            assert due_ids == {"src-fresh-1", "src-fresh-3"}
            labels = {source.source_id: label for source, label in due}
            assert labels["src-fresh-1"] == "stale"
            assert labels["src-fresh-3"] == "never refreshed"
            # Freshness-driven scheduling enqueues only the due sources.
            tasks = await worker.enqueue_due_refreshes(session)
            await session.commit()
        assert {t.source_id for t in tasks} == {"src-fresh-1", "src-fresh-3"}
        assert worker.pending() == [
            ("src-fresh-1", _url()),
            ("src-fresh-3", _url()),
        ]

    async def test_refresh_beat_ingests_revised_document(self, app) -> None:  # type: ignore[no-untyped-def]
        """The scheduled refresh beat acquires a REVISED document
        (near-identical text) through the corrected revision gate."""
        factory = app.state.session_factory
        fetcher = ScriptedFetcher({_url(): DOC_ONE})
        worker = AcquisitionWorker(fetcher=fetcher)
        async with factory() as session:
            source = await _approved_source(session, "src-fresh-4", _url())
            await worker.submit(
                source_id=source.source_id,
                target_url=_url(),
                scope="initial",
                justification="initial ingest",
                requested_by="operator@lightworld.local",
                session=session,
            )
            await worker.run_once(session)
            await session.commit()
        # The revision arrives on a later scheduled refresh.
        fetcher._documents[_url()] = DOC_TWO
        async with factory() as session:
            source = await session.get(SourceModel, "src-fresh-4")
            assert source.refreshed_at is not None
            await worker.submit(
                source_id="src-fresh-4",
                target_url=_url(),
                scope="scheduled-freshness-refresh",
                justification="freshness monitoring scheduled refresh",
                requested_by="knowledge-acquisition-worker",
                session=session,
            )
            outcomes = await worker.run_once(session)
            await session.commit()
        assert outcomes[0].status == "ingested"
        assert outcomes[0].verification is not None
        assert outcomes[0].verification.ok is True
        async with factory() as session:
            chunks = (
                (
                    await session.execute(
                        select(SourceChunkModel.content).where(
                            SourceChunkModel.source_id == "src-fresh-4"
                        )
                    )
                )
                .scalars()
                .all()
            )
            assert chunks
            assert any("second revision" in c for c in chunks)
            assert not any("first revision" in c for c in chunks)


class TestIngestionVerification:
    async def test_verification_detects_hash_mismatch(self, app) -> None:  # type: ignore[no-untyped-def]
        """A source NOT bound to the claimed hash fails verification."""
        from lightworld_ai.knowledge.acquisition_worker import verify_ingestion

        factory = app.state.session_factory
        fetcher = ScriptedFetcher({_url(): DOC_ONE})
        worker = AcquisitionWorker(fetcher=fetcher)
        async with factory() as session:
            source = await _approved_source(session, "src-verify-1", _url())
            await worker.submit(
                source_id=source.source_id,
                target_url=_url(),
                scope="test",
                justification="refresh",
                requested_by="operator@lightworld.local",
                session=session,
            )
            await worker.run_once(session)
            await session.commit()
        async with factory() as session:
            source = await session.get(SourceModel, "src-verify-1")
            verification = await verify_ingestion(
                session,
                source=source,
                expected_sha256="0" * 64,  # never the real hash
                expected_chunks=1,
                # A claimed acquisition run in the FUTURE: the real
                # freshness stamp (from the earlier ingest) necessarily
                # predates it, so the stamp check fails.
                run_started_at=datetime.now(UTC) + timedelta(days=1),
            )
            assert verification.ok is False
            assert verification.checks["content-hash-bound"] is False
            assert verification.checks["freshness-stamped"] is False


class TestWorkerGuards:
    async def test_queue_bound_refuses_overflow(self, app) -> None:  # type: ignore[no-untyped-def]
        factory = app.state.session_factory
        worker = AcquisitionWorker(fetcher=ScriptedFetcher({}), max_tasks=1)
        async with factory() as session:
            source = await _approved_source(session, "src-q-1", _url())
            await worker.submit(
                source_id=source.source_id,
                target_url=_url(),
                scope="test",
                justification="refresh",
                requested_by="operator@lightworld.local",
                session=session,
            )
            with pytest.raises(AcquisitionWorkerError, match="full"):
                await worker.submit(
                    source_id=source.source_id,
                    target_url=_url(),
                    scope="test",
                    justification="refresh",
                    requested_by="operator@lightworld.local",
                    session=session,
                )

    async def test_every_beat_writes_provenance_audit(self, app) -> None:  # type: ignore[no-untyped-def]
        factory = app.state.session_factory
        fetcher = ScriptedFetcher({_url(): DOC_ONE})
        worker = AcquisitionWorker(fetcher=fetcher)
        async with factory() as session:
            source = await _approved_source(session, "src-audit-1", _url())
            await worker.submit(
                source_id=source.source_id,
                target_url=_url(),
                scope="test",
                justification="refresh",
                requested_by="operator@lightworld.local",
                session=session,
            )
            await worker.run_once(session)
            await session.commit()
        async with factory() as session:
            events = (
                (
                    await session.execute(
                        select(AuditEventModel).where(
                            AuditEventModel.action.like("acquisition.%")
                        )
                    )
                )
                .scalars()
                .all()
            )
            actions = [e.action for e in events]
            assert "acquisition.ingested" in actions
            assert any("retry" not in a for a in actions)
