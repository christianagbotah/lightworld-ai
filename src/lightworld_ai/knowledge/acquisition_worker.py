"""Approved-source acquisition worker (DIRECTIVE 009 Task 2 completion).

The full reviewed acquisition LOOP over already-approved sources,
fail-closed at every stage:

  * **Scheduling** - :class:`AcquisitionWorker` maintains a bounded
    queue of :class:`AcquisitionTask` items; ``run_once()`` is one
    deterministic scheduling beat (each queued task is attempted at
    most once per beat, retries rotate to the back of the queue).
  * **Retries** - only TRANSIENT fetch failures (timeouts, connection
    resets, temporary DNS failures) are retried, bounded by
    ``max_attempts`` with exponential backoff; permission and gate
    failures are terminal (a refused license is never re-fetched).
  * **Freshness monitoring** - :meth:`AcquisitionWorker.due_refreshes`
    lists approved, retrieval-permitted sources whose freshness label
    is ``stale`` or ``never refreshed`` (optionally ``aging``), and
    :meth:`enqueue_due_refreshes` schedules their refresh.
  * **Safe network access** - :class:`SafeNetworkFetcher` performs the
    connect-time half of the SSRF contract: the hostname is resolved
    and EVERY resolved address is re-checked against the banned
    networks (loopback/private/reserved/link-local, cloud-metadata)
    BEFORE connecting; the connection goes only to a validated
    address; response size, timeouts, redirects and content types are
    bounded. The default fetcher remains the REFUSING one - no
    external fetching capability is active unless a reviewed fetcher
    is explicitly wired.
  * **Document parsing** - the fetched bytes flow through the
    canonical ``parse_document`` (text/markdown/html only).
  * **Provenance** - every attempt writes an audit event; accepted
    documents flow through ``ingest_document`` (immutable ingestion
    events, versioning, content-hash binding).
  * **Human review** - the worker NEVER auto-approves content: for
    real sources the outcome reports ``awaiting_human_review`` (the
    hash-bound review gate stays fail-closed until a human records
    the decision through the reviewed admin workflow).
  * **Ingestion verification** - :func:`verify_ingestion` re-reads the
    persisted state after ingestion and proves the source is actually
    bound to the fetched content hash, the indexed chunk count, the
    immutable provenance event and the refreshed freshness stamp.

Nothing here can acquire or train on material lacking the required
usage permissions: the acquisition gates, the permission contract and
the ingestion gates all re-run at execution time (never trusting
submission-time state).
"""
from __future__ import annotations

import hashlib
import http.client
import ipaddress
import socket
import ssl
from dataclasses import dataclass, field
from datetime import UTC, datetime
from urllib.parse import urlparse

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from lightworld_ai.gateway.base import EmbeddingProvider
from lightworld_ai.knowledge.acquisition import (
    _BANNED_NETWORKS,
    MAX_URL_LENGTH,
    validate_acquisition,
)
from lightworld_ai.knowledge.ingestion import (
    DocumentKind,
    IngestionError,
    ingest_document,
)
from lightworld_ai.models import AuditEventModel, IngestionEventModel, SourceModel
from lightworld_ai.models import SourceChunkModel as _ChunkModel

DEFAULT_MAX_ATTEMPTS = 3
DEFAULT_RETRY_BACKOFF_SECONDS = 2.0
DEFAULT_REQUEST_TIMEOUT_SECONDS = 15.0
DEFAULT_MAX_RESPONSE_BYTES = 8 * 1024 * 1024  # 8 MiB hard fetch ceiling

_TEXT_KINDS: dict[str, DocumentKind] = {
    "text/html": "html",
    "application/xhtml+xml": "html",
    "text/markdown": "markdown",
    "text/plain": "text",
}

_USER_AGENT = "LightworldAcquisition/1.0 (approved-source refresh)"


class AcquisitionWorkerError(RuntimeError):
    """The worker refused to operate (fail-closed)."""


class TransientFetchError(RuntimeError):
    """A retryable fetch failure (timeout / reset / temporary DNS)."""


@dataclass(frozen=True)
class FetchedDocument:
    """Bytes returned by a safe fetch, with provenance metadata."""

    raw: bytes
    sha256: str
    content_type: str
    status_code: int


class SafeNetworkFetcher:
    """A real fetcher implementing the connect-time SSRF contract.

    The hostname from the reviewed plan is resolved HERE (validation
    time is offline and never resolves); every resolved address is
    re-checked against the banned networks before the connection is
    opened, and the socket connects only to a validated address. TLS
    (when https) verifies the certificate chain against the original
    hostname. Redirects are NOT followed (a foreign-host redirect
    would violate the exact-host-match gate); response size, timeouts
    and content types are bounded.
    """

    name = "safe-http-fetcher-v1"

    def __init__(
        self,
        *,
        request_timeout: float = DEFAULT_REQUEST_TIMEOUT_SECONDS,
        max_response_bytes: int = DEFAULT_MAX_RESPONSE_BYTES,
    ) -> None:
        self.request_timeout = max(1.0, float(request_timeout))
        self.max_response_bytes = int(max_response_bytes)

    # -- SSRF re-validation at connect time --------------------------
    def _validated_addresses(self, host: str, port: int) -> list[tuple]:
        try:
            infos = socket.getaddrinfo(
                host, port, type=socket.SOCK_STREAM
            )
        except socket.gaierror as exc:
            raise TransientFetchError(
                f"dns resolution failed for {host!r}: {exc}"
            ) from exc
        candidates: list[tuple] = []
        for _af, _socktype, _proto, _canonname, sockaddr in infos:
            address = sockaddr[0]
            try:
                addr = ipaddress.ip_address(address)
            except ValueError:  # pragma: no cover - getaddrinfo returns IPs
                continue
            if (
                any(addr in net for net in _BANNED_NETWORKS)
                or addr.is_loopback
                or addr.is_unspecified
                or addr.is_reserved
            ):
                continue  # refused address: never dial it
            candidates.append(sockaddr)
        if not candidates:
            raise AcquisitionWorkerError(
                f"every resolved address for {host!r} is private, "
                "reserved, loopback or link-local; safe fetch refuses"
            )
        return candidates

    def fetch(self, url: str) -> FetchedDocument:
        parsed = urlparse(url)
        if len(url) > MAX_URL_LENGTH:
            raise AcquisitionWorkerError("target URL exceeds the length bound")
        if parsed.scheme not in ("http", "https"):
            raise AcquisitionWorkerError(
                f"scheme {parsed.scheme!r} is not http/https"
            )
        host = parsed.hostname or ""
        if not host:
            raise AcquisitionWorkerError("target URL carries no hostname")
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
        path = parsed.path or "/"
        if parsed.query:
            path = f"{path}?{parsed.query}"

        addresses = self._validated_addresses(host, port)
        last_error: Exception | None = None
        for sockaddr in addresses[:2]:  # bounded failover, never a scan
            sock: socket.socket | None = None
            try:
                sock = socket.create_connection(
                    sockaddr, timeout=self.request_timeout
                )
                if parsed.scheme == "https":
                    context = ssl.create_default_context()
                    sock = context.wrap_socket(
                        sock, server_hostname=host
                    )
                response = http.client.HTTPResponse(
                    sock, method="GET"  # type: ignore[arg-type]
                )
                response.begin()
                status_code = int(response.status or 0)
                if 300 <= status_code < 400:
                    raise AcquisitionWorkerError(
                        f"redirect status {status_code} not followed; "
                        "acquire the final URL through a reviewed proposal"
                    )
                content_type = (response.headers.get("Content-Type") or "").strip()
                media_type = content_type.split(";")[0].strip().lower()
                if media_type and media_type not in _TEXT_KINDS:
                    raise AcquisitionWorkerError(
                        f"content type {media_type!r} is not an approved "
                        "text document type; refusing binary acquisition"
                    )
                declared_length = response.headers.get("Content-Length")
                if declared_length is not None:
                    try:
                        if int(declared_length) > self.max_response_bytes:
                            raise AcquisitionWorkerError(
                                "response exceeds the "
                                f"{self.max_response_bytes}-byte fetch ceiling"
                            )
                    except ValueError:
                        pass  # malformed header: the read cap still applies
                body = response.read(self.max_response_bytes + 1)
                if len(body) > self.max_response_bytes:
                    raise AcquisitionWorkerError(
                        "response exceeds the "
                        f"{self.max_response_bytes}-byte fetch ceiling"
                    )
                if status_code >= 400:
                    raise TransientFetchError(
                        f"http status {status_code} for {url}"
                    )
                return FetchedDocument(
                    raw=body,
                    sha256=hashlib.sha256(body).hexdigest(),
                    content_type=media_type or "text/plain",
                    status_code=status_code,
                )
            except TimeoutError as exc:
                last_error = TransientFetchError(f"timeout: {exc}")
            except (ConnectionError, ssl.SSLError, OSError) as exc:
                # Connection resets/DNS flakes are transient; TLS trust
                # failures with a validated address are not retryable
                # noise - classified transient conservatively within
                # the bounded attempt count.
                last_error = TransientFetchError(f"connection failed: {exc}")
            finally:
                if sock is not None:
                    try:
                        sock.close()
                    except OSError:  # pragma: no cover - defensive
                        pass
        if last_error is not None:
            raise last_error
        raise AcquisitionWorkerError(  # pragma: no cover - unreachable
            "no validated address could be connected"
        )


@dataclass
class AcquisitionTask:
    """One queued acquisition (the reviewed plan for one refresh)."""

    source_id: str
    target_url: str
    scope: str
    justification: str
    requested_by: str
    attempts_used: int = 0
    last_error: str = ""


@dataclass
class AcquisitionVerification:
    """Post-ingestion proof that the persisted state is genuine."""

    checks: dict[str, bool] = field(default_factory=dict)
    serving_allowed: bool = False
    pending_human_review: bool = False

    @property
    def ok(self) -> bool:
        core = (
            self.checks.get("content-hash-bound", False),
            self.checks.get("indexed-chunks", False),
            self.checks.get("provenance-event", False),
            self.checks.get("freshness-stamped", False),
        )
        return all(core)


@dataclass
class AcquisitionOutcome:
    """The result of one acquisition beat for one task."""

    source_id: str
    target_url: str
    status: str  # ingested/unchanged/refused/failed/quarantined/retry
    detail: str = ""
    attempts_used: int = 0
    fetched_sha256: str = ""
    chunk_count: int = 0
    content_version: str = ""
    verification: AcquisitionVerification | None = None


def _kind_for(media_type: str) -> DocumentKind:
    kind = _TEXT_KINDS.get(media_type)
    if kind is None:
        raise AcquisitionWorkerError(
            f"content type {media_type!r} is not an approved text document "
            "type; refusing binary acquisition"
        )
    return kind


async def verify_ingestion(
    session: AsyncSession,
    *,
    source: SourceModel,
    expected_sha256: str,
    expected_chunks: int,
    run_started_at: datetime,
) -> AcquisitionVerification:
    """Prove the persisted state genuinely matches the acquisition.

    Fail-closed checks over the state actually readable from the
    database (never in-process claims): the source is bound to the
    fetched content hash, the chunk index matches the ingested count,
    an immutable provenance event records the acquisition, freshness
    was stamped by THIS run, and the hash-bound human-review serving
    gate state is reported (never auto-approved).
    """
    from lightworld_ai.knowledge.engine import content_serving_allowed

    verification = AcquisitionVerification()
    verification.checks["content-hash-bound"] = (
        str(source.ingested_sha256 or "") == str(expected_sha256)
    )
    chunk_rows = (
        (
            await session.execute(
                select(_ChunkModel.id).where(
                    _ChunkModel.source_id == source.source_id
                )
            )
        )
        .scalars()
        .all()
    )
    verification.checks["indexed-chunks"] = (
        len(chunk_rows) == expected_chunks and expected_chunks > 0
    )
    event = (
        (
            await session.execute(
                select(IngestionEventModel)
                .where(
                    IngestionEventModel.source_id == source.source_id,
                    IngestionEventModel.content_sha256 == str(expected_sha256),
                    IngestionEventModel.quarantined.is_(False),
                )
                .order_by(IngestionEventModel.id.desc())
                .limit(1)
            )
        )
        .scalars()
        .first()
    )
    verification.checks["provenance-event"] = event is not None
    refreshed = source.refreshed_at
    if refreshed is not None and refreshed.tzinfo is None:
        # SQLite returns naive datetimes; treat them as UTC storage
        # values (same normalization as freshness_label).
        refreshed = refreshed.replace(tzinfo=UTC)
    started = run_started_at
    if started is not None and started.tzinfo is None:
        started = started.replace(tzinfo=UTC)
    verification.checks["freshness-stamped"] = bool(
        refreshed is not None and started is not None and refreshed >= started
    )
    verification.serving_allowed = await content_serving_allowed(
        session, source
    )
    verification.pending_human_review = (
        not source.synthetic and not verification.serving_allowed
    )
    return verification


class AcquisitionWorker:
    """The approved-source acquisition loop (one beat per run_once)."""

    def __init__(
        self,
        *,
        fetcher: object | None = None,
        embedder: EmbeddingProvider | None = None,
        operator: str = "knowledge-acquisition-worker",
        max_attempts: int = DEFAULT_MAX_ATTEMPTS,
        retry_backoff_seconds: float = DEFAULT_RETRY_BACKOFF_SECONDS,
        max_tasks: int = 64,
    ) -> None:
        from lightworld_ai.knowledge.acquisition import RefusingFetcher
        from lightworld_ai.knowledge.retrieval import HashingEmbedder

        self._fetcher = fetcher or RefusingFetcher()
        self._embedder = embedder or HashingEmbedder()
        self._operator = str(operator)
        self._max_attempts = max(1, int(max_attempts))
        self._retry_backoff = max(0.0, float(retry_backoff_seconds))
        self._queue: list[AcquisitionTask] = []
        self._max_tasks = max(1, int(max_tasks))

    # ------------------------------------------------------------------
    # Scheduling.
    # ------------------------------------------------------------------
    async def submit(
        self,
        *,
        source_id: str,
        target_url: str,
        scope: str,
        justification: str,
        requested_by: str,
        session: AsyncSession,
    ) -> AcquisitionTask:
        """Queue an acquisition after re-running every gate (fail-closed).

        The gates run AGAIN at execution time; this only admits tasks
        whose proposal is currently valid.
        """
        if len(self._queue) >= self._max_tasks:
            raise AcquisitionWorkerError(
                f"acquisition queue is full ({self._max_tasks} tasks)"
            )
        source = await session.get(SourceModel, source_id)
        if source is None:
            raise AcquisitionWorkerError(f"unknown source: {source_id}")
        # validate_acquisition re-checks approval + retrieval permission
        # + exact host match + SSRF literals; refusal is terminal.
        validate_acquisition(source=source, target_url=target_url)
        task = AcquisitionTask(
            source_id=source_id,
            target_url=target_url,
            scope=scope,
            justification=justification,
            requested_by=requested_by,
        )
        self._queue.append(task)
        return task

    async def due_refreshes(
        self,
        session: AsyncSession,
        *,
        include_aging: bool = False,
    ) -> list[tuple[SourceModel, str]]:
        """Freshness monitoring: sources due for a reviewed refresh.

        Approved, retrieval-permitted sources with freshness label
        ``stale`` or ``never refreshed`` (optionally ``aging``). The
        registered source URL is the refresh target (the exact-host
        gate still applies at submission and execution).
        """
        from lightworld_ai.knowledge.ingestion import freshness_label
        from lightworld_ai.source_policy import Use

        sources = (
            (
                await session.execute(
                    select(SourceModel).where(
                        SourceModel.status == "approved"
                    )
                )
            )
            .scalars()
            .all()
        )
        due: list[tuple[SourceModel, str]] = []
        for source in sources:
            if Use.RETRIEVAL not in frozenset(
                Use(u) for u in (source.approved_uses or [])
            ):
                continue
            label = freshness_label(source.refreshed_at)
            if label in ("stale", "never refreshed") or (
                include_aging and label == "aging"
            ):
                due.append((source, label))
        return due

    async def enqueue_due_refreshes(
        self,
        session: AsyncSession,
        *,
        include_aging: bool = False,
        scope: str = "scheduled-freshness-refresh",
        justification: str = "freshness monitoring scheduled refresh",
    ) -> list[AcquisitionTask]:
        """Schedule refresh tasks for every due source."""
        tasks: list[AcquisitionTask] = []
        for source, _label in await self.due_refreshes(
            session, include_aging=include_aging
        ):
            try:
                tasks.append(
                    await self.submit(
                        source_id=source.source_id,
                        target_url=source.url,
                        scope=scope,
                        justification=justification,
                        requested_by=self._operator,
                        session=session,
                    )
                )
            except Exception:  # gate refusal is terminal
                # A due source failing the gate (e.g. registered URL
                # host changed) is recorded by the audit trail and
                # skipped, never force-fetched.
                session.add(
                    AuditEventModel(
                        actor=self._operator,
                        action="acquisition.refresh_skipped",
                        detail={
                            "source_id": source.source_id,
                            "reason": "gate refusal at scheduling",
                        },
                    )
                )
        await session.flush()
        return tasks

    def pending(self) -> list[tuple[str, str]]:
        """(source_id, target_url) still queued, retries included."""
        return [(task.source_id, task.target_url) for task in self._queue]

    # ------------------------------------------------------------------
    # Execution: one deterministic beat over the queue.
    # ------------------------------------------------------------------
    async def run_once(
        self,
        session: AsyncSession,
        *,
        now: datetime | None = None,
    ) -> list[AcquisitionOutcome]:
        """Attempt every queued task once (retries rotate to the back).

        One beat; retries occur on subsequent beats with exponential
        backoff recorded per task. Terminal outcomes leave the queue.
        """
        if not self._queue:
            return []
        now = now or datetime.now(UTC)
        beat: list[AcquisitionTask] = list(self._queue)
        self._queue.clear()
        outcomes: list[AcquisitionOutcome] = []
        for task in beat:
            outcome = await self._attempt(session, task, now)
            outcomes.append(outcome)
            if outcome.status == "retry-scheduled":
                self._queue.append(task)
        return outcomes

    # ------------------------------------------------------------------
    # One attempt: gates -> fetch -> hash -> parse -> ingest -> verify.
    # ------------------------------------------------------------------
    async def _attempt(
        self,
        session: AsyncSession,
        task: AcquisitionTask,
        now: datetime,
    ) -> AcquisitionOutcome:
        task.attempts_used += 1

        # 1. Gates re-run at execution time (never trust submission).
        source = await session.get(SourceModel, task.source_id)
        if source is None:
            return AcquisitionOutcome(
                source_id=task.source_id,
                target_url=task.target_url,
                status="refused",
                detail=f"unknown source: {task.source_id}",
                attempts_used=task.attempts_used,
            )
        try:
            validate_acquisition(source=source, target_url=task.target_url)
        except Exception as exc:  # terminal refusal
            return await self._record(
                session,
                source,
                task,
                AcquisitionOutcome(
                    source_id=task.source_id,
                    target_url=task.target_url,
                    status="refused",
                    detail=f"acquisition gate refused: {exc}",
                    attempts_used=task.attempts_used,
                ),
                now,
            )

        # 2. Fetch through the wired (or refusing) fetcher.
        fetch = getattr(self._fetcher, "fetch", None)
        if fetch is None:
            raise AcquisitionWorkerError(
                "the wired object is not an acquisition fetcher"
            )
        try:
            fetched = fetch(task.target_url)
        except Exception as exc:
            return await self._retry_or_fail(session, source, task, exc, now)

        # 3. Identical content: a no-op outcome (freshness unchanged).
        if str(source.ingested_sha256 or "") == fetched.sha256:
            outcome = AcquisitionOutcome(
                source_id=task.source_id,
                target_url=task.target_url,
                status="unchanged",
                detail="fetched content hash equals the ingested hash",
                attempts_used=task.attempts_used,
                fetched_sha256=fetched.sha256,
                content_version=str(source.content_version),
            )
            session.add(
                AuditEventModel(
                    actor=self._operator,
                    action="acquisition.unchanged",
                    detail={
                        "source_id": task.source_id,
                        "target_url": task.target_url,
                        "content_sha256": fetched.sha256,
                        "attempts_used": task.attempts_used,
                    },
                )
            )
            await session.flush()
            return outcome

        # 4. Parse + ingest through the canonical pipeline.
        try:
            text = fetched.raw.decode("utf-8")
        except UnicodeDecodeError:
            return await self._record(
                session,
                source,
                task,
                AcquisitionOutcome(
                    source_id=task.source_id,
                    target_url=task.target_url,
                    status="failed",
                    detail="fetched bytes are not valid UTF-8 text",
                    attempts_used=task.attempts_used,
                    fetched_sha256=fetched.sha256,
                ),
                now,
            )
        try:
            kind = _kind_for(fetched.content_type)
            result = await ingest_document(
                session=session,
                source=source,
                kind=kind,
                raw=text,
                embedder=self._embedder,
                operator=self._operator,
                now=now,
            )
        except IngestionError as exc:
            return await self._record(
                session,
                source,
                task,
                AcquisitionOutcome(
                    source_id=task.source_id,
                    target_url=task.target_url,
                    status="refused",
                    detail=f"ingestion refused: {exc}",
                    attempts_used=task.attempts_used,
                    fetched_sha256=fetched.sha256,
                ),
                now,
            )
        if result.quarantined:
            return await self._record(
                session,
                source,
                task,
                AcquisitionOutcome(
                    source_id=task.source_id,
                    target_url=task.target_url,
                    status="quarantined",
                    detail="; ".join(result.quarantine_reasons),
                    attempts_used=task.attempts_used,
                    fetched_sha256=fetched.sha256,
                ),
                now,
            )

        # 5. Verify the persisted state is genuine.
        refreshed = await session.get(SourceModel, task.source_id)
        if refreshed is None:  # pragma: no cover - source existed above
            raise AcquisitionWorkerError(
                f"source vanished mid-acquisition: {task.source_id}"
            )
        verification = await verify_ingestion(
            session,
            source=refreshed,
            expected_sha256=fetched.sha256,
            expected_chunks=result.chunk_count,
            run_started_at=now,
        )
        if not verification.ok:
            outcome = AcquisitionOutcome(
                source_id=task.source_id,
                target_url=task.target_url,
                status="verification-failed",
                detail=(
                    "persisted state does not verify against the "
                    f"acquisition: {verification.checks}"
                ),
                attempts_used=task.attempts_used,
                fetched_sha256=fetched.sha256,
                chunk_count=result.chunk_count,
                content_version=result.content_version,
                verification=verification,
            )
            session.add(
                AuditEventModel(
                    actor=self._operator,
                    action="acquisition.verification_failed",
                    detail={
                        "source_id": task.source_id,
                        "content_sha256": fetched.sha256,
                        "checks": verification.checks,
                    },
                )
            )
            await session.flush()
            return outcome

        status = "ingested"
        detail = "acquired, ingested and verified"
        if verification.pending_human_review:
            detail += "; awaiting human content review before serving"
        return await self._record(
            session,
            refreshed,
            task,
            AcquisitionOutcome(
                source_id=task.source_id,
                target_url=task.target_url,
                status=status,
                detail=detail,
                attempts_used=task.attempts_used,
                fetched_sha256=fetched.sha256,
                chunk_count=result.chunk_count,
                content_version=result.content_version,
                verification=verification,
            ),
            now,
        )

    # ------------------------------------------------------------------
    # Retry policy.
    # ------------------------------------------------------------------
    async def _retry_or_fail(
        self,
        session: AsyncSession,
        source: SourceModel,
        task: AcquisitionTask,
        exc: Exception,
        now: datetime,
    ) -> AcquisitionOutcome:
        transient = isinstance(exc, TransientFetchError)
        if transient and task.attempts_used < self._max_attempts:
            backoff = self._retry_backoff * (2 ** (task.attempts_used - 1))
            task.last_error = str(exc)
            outcome = AcquisitionOutcome(
                source_id=task.source_id,
                target_url=task.target_url,
                status="retry-scheduled",
                detail=(
                    f"transient fetch failure (attempt "
                    f"{task.attempts_used}/{self._max_attempts}); retry in "
                    f"{backoff:.1f}s: {exc}"
                ),
                attempts_used=task.attempts_used,
            )
            session.add(
                AuditEventModel(
                    actor=self._operator,
                    action="acquisition.retry_scheduled",
                    detail={
                        "source_id": task.source_id,
                        "target_url": task.target_url,
                        "attempt": task.attempts_used,
                        "backoff_seconds": backoff,
                        "error": str(exc)[:512],
                    },
                )
            )
            await session.flush()
            return outcome
        return await self._record(
            session,
            source,
            task,
            AcquisitionOutcome(
                source_id=task.source_id,
                target_url=task.target_url,
                status="failed",
                detail=(
                    "fetch failed"
                    + (
                        f" after {task.attempts_used} attempt(s)"
                        if task.attempts_used > 1
                        else ""
                    )
                    + f": {exc}"
                ),
                attempts_used=task.attempts_used,
            ),
            now,
        )

    async def _record(
        self,
        session: AsyncSession,
        source: SourceModel,
        task: AcquisitionTask,
        outcome: AcquisitionOutcome,
        now: datetime,
    ) -> AcquisitionOutcome:
        session.add(
            AuditEventModel(
                actor=self._operator,
                action=f"acquisition.{outcome.status.replace('-', '_')}",
                detail={
                    "source_id": task.source_id,
                    "target_url": task.target_url,
                    "attempts_used": task.attempts_used,
                    "fetched_sha256": outcome.fetched_sha256,
                    "content_version": outcome.content_version,
                    "detail": outcome.detail[:512],
                },
            )
        )
        await session.flush()
        return outcome


__all__ = [
    "AcquisitionOutcome",
    "AcquisitionTask",
    "AcquisitionVerification",
    "AcquisitionWorker",
    "AcquisitionWorkerError",
    "FetchedDocument",
    "SafeNetworkFetcher",
    "TransientFetchError",
    "verify_ingestion",
]
