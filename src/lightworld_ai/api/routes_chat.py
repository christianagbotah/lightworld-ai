"""Grounded streaming chat (SSE) over the provider-independent gateway.

Guarantees enforced on this route:
  * authentication and tenant ownership of the session;
  * per-user rate limit (P0 in-memory placeholder for the quota service);
  * retrieval only through permission-checked approved sources;
  * assistant message persistence with the citations actually emitted;
  * deterministic provider by default - no external calls.
"""
from __future__ import annotations

import json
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
from lightworld_ai.gateway.base import (
    ChatProvider,
    CitationEvent,
    DeltaEvent,
    DoneEvent,
)
from lightworld_ai.knowledge.retrieval import HybridRetriever
from lightworld_ai.models import MessageModel

router = APIRouter(tags=["chat"])


def _sse(event: str, payload: dict[str, object]) -> str:
    return f"event: {event}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"


@router.post("/chat")
async def chat(
    body: ChatRequest,
    request: Request,
    user: AuthContext = Depends(enforce_chat_rate_limit),
    session: AsyncSession = Depends(get_db),
) -> StreamingResponse:
    chat_session = await _get_owned_session(body.session_id, user, session)

    history_stmt = (
        select(MessageModel.role, MessageModel.content)
        .where(MessageModel.session_id == chat_session.id)
        .order_by(MessageModel.created_at, MessageModel.id)
        .limit(20)
    )
    history = [
        (str(role), str(content))
        for role, content in (await session.execute(history_stmt)).all()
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

    async def event_stream() -> AsyncIterator[str]:
        # A dedicated session keeps streaming writes safe after the response
        # has started; the request-scoped session above committed its work.
        factory = request.app.state.session_factory
        stream_session: AsyncSession = factory()
        final: DoneEvent | None = None
        try:
            async for event in provider.generate(
                question=body.message, context=chunks, history=history
            ):
                if isinstance(event, DeltaEvent):
                    yield _sse("delta", {"content": event.content})
                elif isinstance(event, CitationEvent):
                    yield _sse(
                        "citation",
                        {
                            "index": event.index,
                            "source_id": event.source_id,
                            "title": event.title,
                            "publisher": event.publisher,
                            "url": event.url,
                            "license_reference": event.license_reference,
                            "synthetic": event.synthetic,
                            "excerpt": event.excerpt,
                            "score": event.score,
                            "content_version": event.content_version,
                            "refreshed_at": event.refreshed_at,
                        },
                    )
                elif isinstance(event, DoneEvent):
                    final = event
                    yield _sse(
                        "done",
                        {
                            "message_id": event.message_id,
                            "content": event.content,
                            "grounded": event.grounded,
                            "provider": event.provider,
                            "citations": [
                                {
                                    "index": c.index,
                                    "source_id": c.source_id,
                                    "title": c.title,
                                    "publisher": c.publisher,
                                    "url": c.url,
                                    "license_reference": c.license_reference,
                                    "synthetic": c.synthetic,
                                    "excerpt": c.excerpt,
                                    "score": c.score,
                                    "content_version": c.content_version,
                                    "refreshed_at": c.refreshed_at,
                                }
                                for c in event.citations
                            ],
                        },
                    )
            if final is not None:
                stream_session.add(
                    MessageModel(
                        id=final.message_id,
                        session_id=chat_session.id,
                        tenant_id=user.tenant_id,
                        role="assistant",
                        content=final.content,
                        citations=[
                            {
                                "index": c.index,
                                "source_id": c.source_id,
                                "title": c.title,
                                "publisher": c.publisher,
                                "url": c.url,
                                "license_reference": c.license_reference,
                                "synthetic": c.synthetic,
                                "excerpt": c.excerpt,
                                "score": c.score,
                                "content_version": c.content_version,
                                "refreshed_at": c.refreshed_at,
                            }
                            for c in final.citations
                        ],
                        provider=final.provider,
                        grounded=final.grounded,
                    )
                )
                await stream_session.commit()
        except Exception as exc:
            yield _sse("error", {"detail": f"chat pipeline error: {exc}"})
        finally:
            await stream_session.close()

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
