"""Grounded streaming chat (SSE) over the provider-independent gateway.

Guarantees enforced on this route (P0-B/P0-C + DIRECTIVE 004-C/004-D):

  * authentication and tenant ownership of the session;
  * per-user rate limit (P0 in-memory placeholder for the quota service);
  * retrieval only through permission-checked approved sources;
  * conversation history is the LATEST messages (newest 20, not the oldest),
    passed to the provider in chronological order;
  * STREAMING ANSWER INTEGRITY: delta frames are explicitly PROVISIONAL
    ("provisional": true). The drafted answer is validated by the citation
    guard BEFORE it is finalized: concatenated streamed deltas must match the
    terminal content, every sentence must be supported by approved passages,
    citations must validate, output must be bounded. A REJECTED drafted answer
    is never persisted or confirmed as factual: the server replaces it with a
    safe abstention notice (plus a server-generated synthetic caution when
    synthetic material was involved), emits a "replaced" event so clients
    withdraw the provisional text, and the done event carries ONLY the
    validated final content. Citation identifiers, streamed final content
    and persisted content are therefore always consistent;
  * persistence BEFORE the done event: the assistant message is committed
    successfully BEFORE any post-commit SSE yield. The completion flag is
    set IMMEDIATELY after the successful commit, before the first
    post-commit yield, so a client disconnect after the DB commit can never
    produce a duplicate interrupted marker message. If persistence fails the
    client receives a generic error event and NO done event;
  * rollback, cancellation and interrupted-stream handling: a mid-stream
    client disconnect rolls the stream session back, records an interrupted
    assistant marker message (partial provisional content, interrupted=True,
    grounded=False) and an audit event instead of leaking partial state. The
    marker persistence is best-effort (logged if the DB is unreachable); it
    is scheduled synchronously on the running loop through a dedicated
    short-lived engine because a re-delivered cancellation can otherwise
    wedge the request-scoped pool connections;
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

from fastapi import APIRouter, Depends, HTTPException, Request, status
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
from lightworld_ai.billing.service import enforce_chat_quota, meter
from lightworld_ai.citation_guard import enforce as enforce_citation_guard
from lightworld_ai.gateway.base import (
    ChatProvider,
    CitationEvent,
    DeltaEvent,
    DoneEvent,
)
from lightworld_ai.knowledge.evidence_reasoning import (
    decide_answerability,
    safe_refusal_message,
)
from lightworld_ai.knowledge.retrieval import HybridRetriever
from lightworld_ai.lumiguard import (
    enforce_output_integrity as enforce_output_integrity_guard,
)
from lightworld_ai.models import AuditEventModel, MessageModel
from lightworld_ai.routing.capabilities import Capability
from lightworld_ai.text_contract import REPLACED_NOTICE, SYNTHETIC_CAUTION

router = APIRouter(tags=["chat"])

logger = logging.getLogger("lightworld_ai.chat")

HISTORY_WINDOW = 20

# DIRECTIVE 005 Task 2: bounded output is enforced DURING GENERATION, not
# merely after it. The cap matches the citation guard's default
# max_answer_chars so the during-generation gate and the post-generation
# integrity gate agree on one bound. Aligned with citation_guard.enforce()
# defaults.
MAX_STREAMED_ANSWER_CHARS = 6000

# Strong references for fire-and-forget interrupted-stream marker tasks so
# they are never garbage-collected mid-flight.
_BACKGROUND_MARKER_TASKS: set[asyncio.Task[None]] = set()

_ERROR_EVENT_DETAIL = (
    "The chat service could not complete this request. No internal details "
    "are exposed; the failure has been logged for the operating team."
)

# DIRECTIVE 013 correction 1: the evidence-grounded answerability gate
# is wired into the REAL answering pipeline (this route), not kept as a
# standalone experimental module. A refused turn streams a
# platform-authored safe refusal (deterministic text, no citations,
# grounded=False — same integrity contract as router-produced content);
# an answerable turn generates from the SELECTED current passages only.
EVIDENCE_GATE_PROVIDER_NAME = "evidence-reasoning-gate"


async def _evidence_refusal_stream(
    refusal_text: str,
) -> AsyncIterator[DeltaEvent | CitationEvent | DoneEvent]:
    """Platform-authored stream of the evidence gate's safe refusal."""
    for start in range(0, len(refusal_text), 48):
        yield DeltaEvent(content=refusal_text[start : start + 48])
    yield DoneEvent(
        message_id=f"evidence-{uuid.uuid4()}",
        content=refusal_text,
        grounded=False,
        provider=EVIDENCE_GATE_PROVIDER_NAME,
        citations=[],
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

    # DIRECTIVE 005 Task 5: quota enforcement BEFORE the message is metered
    # or processed - a quota breach never consumes or streams a message.
    try:
        await enforce_chat_quota(
            session, user.tenant_id,
            sandbox_allowed=request.app.state.settings.environment != "production",
        )
    except LookupError as exc:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail=str(exc)
        ) from exc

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

    retriever = HybridRetriever(embedder=request.app.state.embedding_provider)
    chunks, _candidate_count = await retriever.retrieve(session, body.message)

    # DIRECTIVE 009 Task 4: TENANT-AUTHORIZED document attachments.
    # Real document ids are resolved against the requesting tenant's OWN
    # document library (cross-tenant or unknown ids fail closed); the
    # documents' VERIFIED content becomes additional provider evidence
    # for the turn, and the effective attachment kinds are DERIVED from
    # the real documents instead of trusting client-supplied labels.
    from lightworld_ai.documents.qa import document_chunk, document_kinds
    from lightworld_ai.documents.service import tenant_document

    attachment_documents = []
    if body.attachment_document_ids:
        for document_id in body.attachment_document_ids:
            doc_row = await tenant_document(session, user.tenant_id, document_id)
            if doc_row is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail=(
                        f"attachment document not found or not authorized "
                        f"for this tenant: {document_id}"
                    ),
                )
            if doc_row.status != "ready":
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=(
                        f"attachment document {document_id} is not ready "
                        f"(status={doc_row.status})"
                    ),
                )
            if not (doc_row.protected_text or "").strip():
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=(
                        f"attachment document {document_id} has no verified "
                        "text content"
                    ),
                )
            attachment_documents.append(doc_row)
        # The documents' verified chunks join the turn's evidence context.
        chunks = [document_chunk(row) for row in attachment_documents] + chunks

    attachment_kinds = list(body.attachment_kinds or [])
    if attachment_documents:
        # Real kinds derived from VERIFIED documents take precedence over
        # client labels (labels only add kinds, never replace).
        for kind in document_kinds(attachment_documents):
            if kind not in attachment_kinds:
                attachment_kinds.append(kind)

    # DIRECTIVE 006 Task 5: language routing (request field overrides the
    # stored preference). The plan carries the honest instruction - for a
    # corpus-pending Ghanaian language the instruction explicitly refuses
    # to pretend fluency - and the effective language is persisted on both
    # messages for multilingual audit.
    from lightworld_ai.languages.multilingual import resolve_language_plan
    from lightworld_ai.models import UserLanguagePreferenceModel

    requested_language = body.language
    preference_fallback = "en"
    if requested_language is None:
        pref_row = (
            await session.execute(
                select(UserLanguagePreferenceModel).where(
                    UserLanguagePreferenceModel.user_id == user.user_id
                )
            )
        ).scalar_one_or_none()
        if pref_row is not None:
            requested_language = pref_row.primary_language
            preference_fallback = pref_row.fallback_language
    language_plan = resolve_language_plan(
        requested_language,
        fallback=preference_fallback,
    )
    provider: ChatProvider = request.app.state.chat_provider

    # DIRECTIVE 008 Task 2: capability routing in front of the provider.
    # The router classifies the message deterministically; pure
    # arithmetic delegates to the verified dual-method calculation tool,
    # and confidently-detected-but-unavailable capabilities (code
    # generation, Ghanaian translation) answer with an honest refusal.
    # Everything else stays on the grounded chat stack.
    from lightworld_ai.routing.router import build_router

    capability_router = getattr(request.app.state, "capability_router", None)
    if capability_router is None:
        capability_router = build_router(request.app.state)
        request.app.state.capability_router = capability_router
    routing_decision = capability_router.route(
        body.message, attachment_kinds=attachment_kinds
    )
    tool_event_stream = None
    if routing_decision.delegated_to_tool:
        tool_event_stream = capability_router.calculation_stream(routing_decision)
    elif (
        not routing_decision.available
        and routing_decision.capability is not Capability.GENERAL_CONVERSATION
    ):
        tool_event_stream = capability_router.refusal_stream(routing_decision)
    routed_to_tool = tool_event_stream is not None

    # DIRECTIVE 013 correction 1: the evidence-grounded answerability
    # gate runs in the REAL answering pipeline. Every non-tool-routed
    # turn is judged against the actual retrieved + tenant-authorized
    # evidence BEFORE the provider generates: a refused turn streams
    # the platform-authored safe refusal (with the named reason) and
    # NEVER reaches the provider; an answerable turn generates from the
    # SELECTED current passages only — stale, superseded, sub-threshold
    # and irrelevant passages never become provider context.
    evidence_decision = None
    evidence_refusal_stream = None
    provider_context = chunks
    if not routed_to_tool:
        evidence_decision = decide_answerability(body.message, chunks)
        if not evidence_decision.answerable:
            evidence_refusal_stream = _evidence_refusal_stream(
                safe_refusal_message(evidence_decision)
            )
        else:
            selected_ids = set(evidence_decision.used_chunk_ids)
            provider_context = [
                c for c in chunks if c.chunk_id in selected_ids
            ]
    evidence_refused = evidence_refusal_stream is not None
    # Platform-authored content (tool stream or evidence refusal):
    # deterministic text the platform itself verified, no citations,
    # no evidence-grounding claim — the citation guard does not apply.
    platform_authored = routed_to_tool or evidence_refused

    user_message = MessageModel(
        id=str(uuid.uuid4()),
        session_id=chat_session.id,
        tenant_id=user.tenant_id,
        role="user",
        content=body.message,
        language=language_plan.effective,
    )
    session.add(user_message)
    # DIRECTIVE 005 Task 5: meter the accepted message (append-only usage
    # event) in the same transaction as the user turn.
    await meter(session, tenant_id=user.tenant_id, user_id=user.user_id)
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
        streamed_chars = 0
        output_overflow = False
        interrupted = False
        completed = False
        try:
            # DIRECTIVE 008 Task 2: surface the routing decision as an
            # early informational frame (capability, handler, tool).
            route_frame = routing_decision.to_dict()
            if attachment_documents:
                # DIRECTIVE 009 Task 4: the frame records the REAL
                # tenant-authorized document attachments (ids, verified
                # kinds and content budgets) - never client labels alone.
                route_frame["attachments"] = {
                    "document_ids": [row.id for row in attachment_documents],
                    "verified_kinds": document_kinds(attachment_documents),
                    "context_chunks": len(attachment_documents),
                }
            yield _sse("route", route_frame)
            if evidence_decision is not None:
                # DIRECTIVE 013: the evidence gate's decision is surfaced
                # as an audit frame — selected current passages, detected
                # gaps, conflicts and supersession advisories — so a client
                # can see WHY an answer is grounded on exactly this set.
                yield _sse("evidence", evidence_decision.to_dict())
            done_event: DoneEvent | None = None
            buffered_citations: list[CitationEvent] = []
            event_source = (
                tool_event_stream
                if tool_event_stream is not None
                else (
                    evidence_refusal_stream
                    if evidence_refusal_stream is not None
                    else provider_ref.generate(
                        # DIRECTIVE 006 Task 5: the language instruction rides
                        # with the question (never persisted as user content) so
                        # every provider honours the language plan without
                        # contract changes.
                        question=f"{language_plan.instruction}\n\n{body.message}",
                        # DIRECTIVE 013 correction 1: the provider's evidence
                        # context is the SELECTED current passages, never the
                        # raw retrieval set the selection stage rejected.
                        context=provider_context,
                        history=history,
                    )
                )
            )
            async for event in event_source:
                if isinstance(event, DeltaEvent):
                    # DIRECTIVE 005 Task 2: output size limits are enforced
                    # DURING generation. The cap is checked BEFORE the delta
                    # is appended or yielded: no byte beyond the bound is ever
                    # streamed to the client, and the provider loop is stopped
                    # immediately instead of buffering an oversized answer.
                    if streamed_chars + len(event.content) > MAX_STREAMED_ANSWER_CHARS:
                        output_overflow = True
                        break
                    streamed_text.append(event.content)
                    streamed_chars += len(event.content)
                    # DIRECTIVE 004-C: delta frames are explicitly
                    # PROVISIONAL. Unvalidated content is never presented as
                    # verified information; it is confirmed only by the done
                    # event after the integrity gate passes, and withdrawn by
                    # the "replaced" event when the gate rejects.
                    yield _sse("delta", {"content": event.content, "provisional": True})
                elif isinstance(event, CitationEvent):
                    # P0-C: citation frames are buffered, never streamed raw.
                    # Only guard-validated citations are emitted (immediately
                    # before the done event); fabricated citations never
                    # reach the client.
                    buffered_citations.append(event)
                elif isinstance(event, DoneEvent):
                    done_event = event

            if output_overflow:
                # DIRECTIVE 005 Task 2: an answer that would exceed the
                # bounded-output limit is stopped mid-generation. The unsafe
                # partial draft is WITHDRAWN ("replaced" frame clears the
                # provisional text on the client), never persisted as an
                # assistant message, never confirmed, and the failure is
                # surfaced as a bounded generic error. The enforcement is
                # recorded in the audit trail with the request id.
                logger.warning(
                    "answer exceeded the bounded-output limit mid-generation "
                    "(request %s): %d characters streamed, cap %d",
                    request_id,
                    streamed_chars,
                    MAX_STREAMED_ANSWER_CHARS,
                )
                yield _sse(
                    "replaced",
                    {
                        "code": "output_limit_exceeded",
                        "provisional_characters": streamed_chars,
                        "violations": 1,
                    },
                )
                stream_session.add(
                    AuditEventModel(
                        tenant_id=tenant_id,
                        actor="chat-output-limiter",
                        action="chat.output_limit_enforced",
                        detail={
                            "session_id": session_id,
                            "request_id": request_id,
                            "provisional_characters": streamed_chars,
                            "cap": MAX_STREAMED_ANSWER_CHARS,
                        },
                    )
                )
                await stream_session.commit()
                yield _sse(
                    "error",
                    {
                        "detail": (
                            "The drafted answer exceeded the output limit and "
                            "was stopped before completion. Nothing was saved."
                        )
                    },
                )
                return

            if done_event is None:
                # Provider contract violation: no terminal event.
                logger.error(
                    "chat provider %s ended without a done event (request %s)",
                    provider_ref.name,
                    request_id,
                )
                yield _sse("error", {"detail": _ERROR_EVENT_DETAIL})
                return

            # DIRECTIVE 004-C: integrity gate BEFORE anything is finalized,
            # persisted or confirmed. The guard computes the grounded verdict
            # from verbatim evidence support and validates every citation
            # against the approved retrieved passages; the streamed deltas
            # must concatenate to exactly the terminal content.
            streamed_joined = "".join(streamed_text)
            content_consistent = streamed_joined == done_event.content
            synthetic_involved = False

            if routed_to_tool or evidence_refused:
                # DIRECTIVE 008 Task 2 / DIRECTIVE 013 correction 1:
                # tool/router/evidence-gate-produced answers are
                # platform-authored deterministic content verified by
                # the platform itself (the calculator's dual-method
                # agreement; the router's static refusal text; the
                # evidence gate's fail-closed refusal). They carry NO
                # citations and claim NO evidence grounding
                # (grounded=False), so the evidence citation guard does
                # not apply; their integrity contract is delta/terminal
                # consistency + bounded output.
                integrity_violations = (
                    []
                    if content_consistent
                    else [
                        "streamed deltas do not match the terminal answer content"
                    ]
                )
                replaced = bool(integrity_violations)
                if not replaced:
                    final_content = done_event.content
                    final_grounded = done_event.grounded
                    final_citations: list[CitationEvent] = []
                    if evidence_refused:
                        # DIRECTIVE 013 correction 1: the evidence-gate
                        # refusal is itself audited on the persisted
                        # stream record — the named reason is retained.
                        stream_session.add(
                            AuditEventModel(
                                tenant_id=tenant_id,
                                actor=EVIDENCE_GATE_PROVIDER_NAME,
                                action="chat.evidence_refusal",
                                detail={
                                    "session_id": session_id,
                                    "request_id": request_id,
                                    "refusal_reason": (
                                        evidence_decision.refusal_reason
                                        if evidence_decision is not None
                                        else ""
                                    ),
                                    "missing_information": (
                                        evidence_decision.to_dict()[
                                            "missing_information"
                                        ]
                                        if evidence_decision is not None
                                        else []
                                    ),
                                },
                            )
                        )
            else:
                report = enforce_citation_guard(
                    answer=done_event.content,
                    provider_reported_grounded=done_event.grounded,
                    citations=buffered_citations,
                    # DIRECTIVE 013 correction 1: the citation guard
                    # validates against exactly the SELECTED evidence the
                    # provider actually saw (not the rejected retrieval
                    # set), so a fabricated citation of a rejected passage
                    # fails.
                    retrieved=provider_context,
                    max_answer_chars=MAX_STREAMED_ANSWER_CHARS,
                )

                # DIRECTIVE 012 Task 4: LumiGuard hardening - additive,
                # named checks layered on the verbatim citation guard:
                # fabricated statistics, unsupported factual claims,
                # misleading citations (support-direction) and prompt
                # injection screening of the retrieved chunks. Tool-routed
                # answers skip this gate (platform-verified content).
                lumiguard_report = enforce_output_integrity_guard(
                    answer=done_event.content,
                    citations=buffered_citations,
                    # DIRECTIVE 013 correction 1: screening runs on the
                    # SELECTED provider context — the same passages the
                    # answer was generated from.
                    retrieved=provider_context,
                )

                integrity_violations = list(report.violations) + list(
                    lumiguard_report.violations
                )
                if not content_consistent:
                    integrity_violations.append(
                        "streamed deltas do not match the terminal answer content"
                    )

                # A drafted answer is REJECTED (replaced with a safe
                # abstention) when any integrity violation exists, or when
                # the provider claims grounding that the evidence does not
                # support. A clean provider abstention (no citations, no
                # unsupported sentences, no violations) is preserved as an
                # appropriate abstention response.
                replaced = bool(integrity_violations) or (
                    done_event.grounded and not report.grounded
                )

            if replaced:
                logger.warning(
                    "answer integrity gate rejected the drafted answer "
                    "(request %s): %s",
                    request_id,
                    "; ".join(integrity_violations[:10]),
                )
                if not routed_to_tool and not evidence_refused:
                    # Server-generated replacement: platform-authored notice,
                    # plus the mandatory synthetic caution when synthetic
                    # material was involved in the retrieval for this
                    # question.
                    synthetic_involved = (
                        report.synthetic_used  # type: ignore[union-attr]
                        or any(
                            citation.synthetic for citation in buffered_citations
                        )
                    )
                final_content = REPLACED_NOTICE
                if synthetic_involved:
                    final_content = f"{REPLACED_NOTICE} {SYNTHETIC_CAUTION}"
                final_grounded = False
                final_citations = []
            elif not platform_authored:
                # Provider path only (an evidence-gate refusal or tool
                # answer is already finalised in the platform branch).
                final_content = done_event.content
                final_grounded = report.grounded
                final_citations = list(report.citations)

            # P0-B correction: PERSIST FIRST, then confirm. Only after a
            # successful commit is the completion flag set - IMMEDIATELY,
            # before the first post-commit yield - so a disconnect after the
            # DB commit cannot create a duplicate interrupted message.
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
                    language=language_plan.effective,
                )
            )
            if not language_plan.generation_supported:
                # DIRECTIVE 006 Task 5: record honestly that the response is
                # in a language whose generation is NOT verified - no
                # accuracy or fluency claim is implied.
                stream_session.add(
                    AuditEventModel(
                        tenant_id=tenant_id,
                        actor="chat-language-router",
                        action="chat.unverified_language_response",
                        detail={
                            "session_id": session_id,
                            "message_id": done_event.message_id,
                            "language": language_plan.effective,
                            "note": language_plan.honesty_note,
                        },
                    )
                )
            if replaced:
                stream_session.add(
                    AuditEventModel(
                        tenant_id=tenant_id,
                        actor="chat-integrity-gate",
                        action="chat.answer_replaced",
                        detail={
                            "session_id": session_id,
                            "request_id": request_id,
                            "message_id": done_event.message_id,
                            "provisional_characters": len(streamed_joined),
                            "violations": integrity_violations[:10],
                            "synthetic_involved": synthetic_involved,
                        },
                    )
                )
            await stream_session.commit()
            completed = True

            # DIRECTIVE 004-C: only guard-validated citations are emitted to
            # the client, after persistence, right before the done event.
            for citation in final_citations:
                yield _sse("citation", _citation_payload(citation))
            if replaced:
                # Withdraw the provisional content: the done event's content
                # supersedes everything streamed so far.
                yield _sse(
                    "replaced",
                    {
                        "code": "unverified_answer_withheld",
                        "provisional_characters": len(streamed_joined),
                        "violations": len(integrity_violations),
                    },
                )
            yield _sse(
                "done",
                {
                    "message_id": done_event.message_id,
                    "content": final_content,
                    "grounded": final_grounded,
                    "provider": done_event.provider,
                    "replaced": replaced,
                    "citations": [_citation_payload(c) for c in final_citations],
                },
            )
        except (GeneratorExit, asyncio.CancelledError):
            # P0-B: the client disconnected mid-stream. If the assistant
            # message was already committed, completed is True and NO extra
            # interrupted marker is created (disconnect-after-commit can no
            # longer duplicate the message). Otherwise the interrupted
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
                # Best-effort marker (documented limitation): the partial
                # provisional content is recorded with interrupted=True. If
                # the database is unreachable the marker is logged and lost;
                # a subsequent request reconciles from the persisted history.
                _schedule_interrupted_marker(
                    partial="".join(streamed_text),
                    session_id=session_id,
                    tenant_id=tenant_id,
                    # DIRECTIVE 008/013: interrupted tool-routed streams
                    # carry the tool's name and interrupted evidence-gate
                    # refusals carry the gate's name, not the chat
                    # provider's.
                    provider_name=(
                        str(routing_decision.tool)
                        if routed_to_tool and routing_decision.tool
                        else (
                            EVIDENCE_GATE_PROVIDER_NAME
                            if evidence_refused
                            else provider_ref.name
                        )
                    ),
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
