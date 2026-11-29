"""Grounded streaming chat (SSE) over the provider-independent gateway.

Guarantees enforced on this route (P0-B/P0-C corrections included):

  * authentication and tenant ownership of the session;
  * per-user rate limit (P0 in-memory placeholder for the quota service);
  * retrieval only through permission-checked approved sources;
  * conversation history is the LATEST messages (newest 20, not the oldest),
    passed to the provider in chronological order;
  * citation integrity: the citation guard validates every emitted citation
    against the approved retrieved passages and computes the final grounded
    verdict from evidence support - never from the mere presence of context;
  * persistence BEFORE the done event: the assistant message is committed
    successfully BEFORE the final SSE done event is emitted. If persistence
    fails the client receives a generic error event and NO done event;
  * rollback, cancellation and interrupted-stream handling: a client
    disconnect rolls the stream session back, records an interrupted
    assistant message (partial content, interrupted=True, grounded=False)
    and an audit event instead of leaking partial state;
  * no internal exception details ever reach the client: failures are logged
    server-side with the request id and surfaced as a generic error event;
  * deterministic provider by default - no external calls.
"""
from __future__ import annotations

import asyncio
import json
import logging
import uuid
from collections.abc import AsyncIterator

from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from lightworld_ai.api.deps import (
    AuthContext,
    enforce_chat_rate_limit,
    get_db,
)
from lightworld_ai.api.routes_sessions import _get_owned_session
from lightworld_ai.api.schemas import ChatRequest
from lightworld_ai.citation_guard import enforce as enforce_citation_guard
from lightworld_ai.gateway.base import (
    ChatProvider,
    CitationEvent,
    DeltaEvent,
    DoneEvent,
)
from lightworld_ai.knowledge.retrieval import HybridRetriever
from lightworld_ai.models import AuditEventModel, MessageModel

router = APIRouter(tags=["chat"])

logger = logging.getLogger("lightworld_ai.chat")

HISTORY_WINDOW = 20

# Strong references for fire-and-forget interrupted-stream marker tasks so
# they are never garbage-collected mid-flight.
_BACKGROUND_MARKER_TASKS: set[asyncio.Task[None]] = set()

_ERROR_EVENT_DETAIL = (
    "The chat service could not complete this request. No internal details "
    "are exposed; the failure has been logged for the operating team."
)


def _schedule_interrupted_marker(
    *,
    partial: str,
    session_id: str,
    tenant_id: str,
    provider_name: str,
    request_id: str,
    database_url: str,
) -> None:
    """P0-B: schedule the interrupted-stream marker persistence synchronously.

    Called from the generator's finally block after a client disconnect. The
    task is created on the running loop WITHOUT any await, so a re-delivered
    cancellation cannot prevent record-keeping. A dedicated short-lived
    engine is used because the request pool may hold connections wedged by
    the cancellation tearing the stream down.
    """

    async def _persist() -> None:
        from lightworld_ai.db import create_engine_from_url, create_session_factory

        marker_engine = create_engine_from_url(database_url)
        marker_factory = create_session_factory(marker_engine)
        marker_session: AsyncSession = marker_factory()
        try:
            marker_session.add(
                MessageModel(
                    id=str(uuid.uuid4()),
                    session_id=session_id,
                    tenant_id=tenant_id,
                    role="assistant",
                    content=partial,
                    citations=[],
                    provider=provider_name,
                    grounded=False,
                    interrupted=True,
                )
            )
            marker_session.add(
                AuditEventModel(
                    tenant_id=tenant_id,
                    actor="chat-stream",
                    action="chat.interrupted",
                    detail={
                        "session_id": session_id,
                        "request_id": request_id,
                        "partial_characters": len(partial),
                    },
                )
            )
            await marker_session.commit()
        except Exception:  # pragma: no cover - best-effort marker
            logger.exception("failed to persist interrupted-stream marker")
        finally:
            try:
                await marker_session.close()
            except Exception:  # pragma: no cover - cleanup only
                logger.debug("marker session close failed")
            await marker_engine.dispose()

    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:  # pragma: no cover - loop already closed
        logger.error("no running loop; cannot schedule interrupted marker")
        return
    # A module-level registry keeps strong references to fire-and-forget
    # marker tasks so they are never garbage-collected mid-flight.
    task = loop.create_task(_persist())
    _BACKGROUND_MARKER_TASKS.add(task)
    task.add_done_callback(_BACKGROUND_MARKER_TASKS.discard)


def _sse(event: str, payload: dict[str, object]) -> str:
    return f"event: {event}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"


class GuardedStreamingResponse(StreamingResponse):
    """P0-B: a StreamingResponse that closes its SSE generator deterministically.

    On a client disconnect the ASGI/Starlette layer cancels (or abandons)
    the body iterator: without this guard the generator would only be cleaned
    up at garbage-collection time, far too late for interrupted-stream
    bookkeeping. This subclass closes the generator the moment the streaming
    loop is cancelled or the transport fails, which throws GeneratorExit into
    the suspended generator and runs its except/finally path immediately:
    the interrupted marker and audit event are recorded, and no done event
    can ever be emitted for an interrupted stream.
    """

    async def stream_response(self, send) -> None:  # type: ignore[no-untyped-def]
        try:
            await super().stream_response(send)
        except (
            asyncio.CancelledError,
            GeneratorExit,
        ):
            await self._close_body()
            raise
        except OSError:
            # Starlette converts OSError into ClientDisconnect; close the
            # generator first so interruption bookkeeping still runs.
            await self._close_body()
            raise

    async def _close_body(self) -> None:
        body = self.body_iterator
        close = getattr(body, "aclose", None)
        if close is None:
            return
        try:
            await asyncio.shield(close())
        except (asyncio.CancelledError, GeneratorExit, Exception):
            # The shielded aclose completes in the background; the marker
            # task is scheduled synchronously inside the generator's finally.
            logger.debug("stream body close ran under cancellation")


def _citation_payload(citation: CitationEvent) -> dict[str, object]:
    return {
        "index": citation.index,
        "source_id": citation.source_id,
        "title": citation.title,
        "publisher": citation.publisher,
        "url": citation.url,
        "license_reference": citation.license_reference,
        "synthetic": citation.synthetic,
        "excerpt": citation.excerpt,
        "score": citation.score,
        "content_version": citation.content_version,
        "refreshed_at": citation.refreshed_at,
    }


@router.post("/chat")
async def chat(
    body: ChatRequest,
    request: Request,
    user: AuthContext = Depends(enforce_chat_rate_limit),
    session: AsyncSession = Depends(get_db),
) -> StreamingResponse:
    chat_session = await _get_owned_session(body.session_id, user, session)

    # P0-B correction: retrieve the LATEST conversation messages (newest
    # window), then return them to chronological order for the provider.
    history_stmt = (
        select(MessageModel.role, MessageModel.content)
        .where(MessageModel.session_id == chat_session.id)
        .order_by(MessageModel.created_at.desc(), MessageModel.id.desc())
        .limit(HISTORY_WINDOW)
    )
    history = [
        (str(role), str(content))
        for role, content in reversed((await session.execute(history_stmt)).all())
    ]

    retriever = HybridRetriever()
    chunks, _candidate_count = await retriever.retrieve(session, body.message)

    provider: ChatProvider = request.app.state.chat_provider

    user_message = MessageModel(
        id=str(uuid.uuid4()),
        session_id=chat_session.id,
        tenant_id=user.tenant_id,
        role="user",
        content=body.message,
    )
    session.add(user_message)
    await session.commit()

    session_id = chat_session.id
    tenant_id = user.tenant_id
    provider_ref = provider

    async def event_stream() -> AsyncIterator[str]:
        # A dedicated session keeps streaming writes safe after the response
        # has started; the request-scoped session above committed its work.
        factory = request.app.state.session_factory
        stream_session: AsyncSession = factory()
        request_id = getattr(request.state, "request_id", "")
        streamed_text: list[str] = []
        interrupted = False
        completed = False
        try:
            done_event: DoneEvent | None = None
            buffered_citations: list[CitationEvent] = []
            async for event in provider_ref.generate(
                question=body.message, context=chunks, history=history
            ):
                if isinstance(event, DeltaEvent):
                    streamed_text.append(event.content)
                    yield _sse("delta", {"content": event.content})
                elif isinstance(event, CitationEvent):
                    # P0-C: citation frames are buffered, never streamed raw.
                    # Only guard-validated citations are emitted (immediately
                    # before the done event); fabricated citations never
                    # reach the client.
                    buffered_citations.append(event)
                elif isinstance(event, DoneEvent):
                    done_event = event

            if done_event is None:
                # Provider contract violation: no terminal event.
                logger.error(
                    "chat provider %s ended without a done event (request %s)",
                    provider_ref.name,
                    request_id,
                )
                yield _sse("error", {"detail": _ERROR_EVENT_DETAIL})
                return

            # P0-C: integrity gate before anything is persisted or confirmed.
            report = enforce_citation_guard(
                answer=done_event.content,
                provider_reported_grounded=done_event.grounded,
                citations=buffered_citations,
                retrieved=chunks,
            )
            if report.violations:
                logger.warning(
                    "citation guard violations (request %s): %s",
                    request_id,
                    "; ".join(report.violations[:10]),
                )

            final_content = done_event.content
            final_grounded = report.grounded
            final_citations = list(report.citations)

            # P0-B correction: PERSIST FIRST, then emit done. Only after a
            # successful commit does the client receive the done event.
            stream_session.add(
                MessageModel(
                    id=done_event.message_id,
                    session_id=session_id,
                    tenant_id=tenant_id,
                    role="assistant",
                    content=final_content,
                    citations=[_citation_payload(c) for c in final_citations],
                    provider=done_event.provider,
                    grounded=final_grounded,
                    interrupted=False,
                )
            )
            await stream_session.commit()
            # P0-C: only guard-validated citations are emitted to the client,
            # after persistence, right before the done event.
            for citation in final_citations:
                yield _sse("citation", _citation_payload(citation))
            yield _sse(
                "done",
                {
                    "message_id": done_event.message_id,
                    "content": final_content,
                    "grounded": final_grounded,
                    "provider": done_event.provider,
                    "citations": [_citation_payload(c) for c in final_citations],
                },
            )
            if report.violations:
                yield _sse(
                    "notice",
                    {
                        "code": "citation_integrity_violations",
                        "count": len(report.violations),
                        "grounded": False,
                    },
                )
            completed = True
        except (GeneratorExit, asyncio.CancelledError):
            # P0-B: the client disconnected mid-stream. The interrupted
            # assistant marker (interrupted=True, grounded=False) plus an
            # audit event are scheduled SYNCHRONOUSLY in the finally block
            # below - a re-delivered cancellation can never prevent the
            # record-keeping task from being scheduled, and no done event is
            # ever emitted for an interrupted stream.
            interrupted = True
            raise
        except Exception as exc:
            # P0-B: no internal exception details reach the client.
            await stream_session.rollback()
            logger.exception(
                "chat pipeline error (request %s, tenant %s): %s",
                request_id,
                tenant_id,
                exc,
            )
            yield _sse("error", {"detail": _ERROR_EVENT_DETAIL})
        finally:
            if interrupted and not completed:
                _schedule_interrupted_marker(
                    partial="".join(streamed_text),
                    session_id=session_id,
                    tenant_id=tenant_id,
                    provider_name=provider_ref.name,
                    request_id=request_id,
                    database_url=request.app.state.settings.database_url,
                )
            try:
                await stream_session.close()
            except (asyncio.CancelledError, GeneratorExit, Exception):
                logger.debug("stream session close interrupted by cancellation")

    return GuardedStreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
