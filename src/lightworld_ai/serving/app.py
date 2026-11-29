"""OpenAI-compatible HTTP surface for the isolated serving runtime.

DIRECTIVE 008 Task 1. This is a STANDALONE ASGI application - it mounts no
database, no application settings and no tenant state. It is designed to run
in its own process (see ``scripts/serve_local_model.py``) so model-serving
workloads never share the API server's process, memory or credentials.

Endpoints (OpenAI-compatible subset plus Lightworld serving conventions):

* ``GET  /v1/models``                     - served model NAME (never proof
  of loaded weights; that's what ``/v1/identity`` is for).
* ``POST /v1/chat/completions``           - SSE streaming (``stream:true``)
  or JSON completion; cancellation via client disconnect or the explicit
  cancel endpoint.
* ``POST /v1/generations/{id}/cancel``    - explicit cancellation.
* ``GET  /v1/tokenizer``                  - tokenizer revision + content
  hash + context window (Lightworld serving convention consumed by the
  verified gateway).
* ``GET  /v1/identity``                   - THE LIVE PROOF OF LOADED
  WEIGHTS: the artifact sha256 computed from the bytes the engine actually
  read at load time.
* ``GET  /health`` / ``GET /ready``       - liveness vs readiness.
* ``GET  /v1/stats``                      - health-monitoring counters.

Authentication: when ``api_key`` is configured every endpoint (except
``/health``) requires ``Authorization: Bearer <key>`` and answers 401
without it - the same fail-closed posture the verified gateway probes for.
"""
from __future__ import annotations

import json
import time
import uuid
from collections.abc import AsyncIterator

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse, Response, StreamingResponse

from lightworld_ai.serving.runtime import ModelServingRuntime, ServingRuntimeError

router = APIRouter()


def _get_runtime(request: Request) -> ModelServingRuntime:
    runtime: ModelServingRuntime | None = getattr(
        request.app.state, "serving_runtime", None
    )
    if runtime is None:  # pragma: no cover - wiring error, fail-closed
        raise HTTPException(status_code=503, detail="serving runtime not configured")
    return runtime


def _authorize(request: Request, runtime: ModelServingRuntime) -> None:
    header = request.headers.get("authorization", "")
    provided = header.removeprefix("Bearer ").strip() if header else ""
    if not runtime.check_api_key(provided or None):
        raise HTTPException(status_code=401, detail="invalid serving API key")


@router.get("/v1/models")
async def list_models(request: Request) -> dict[str, object]:
    runtime = _get_runtime(request)
    _authorize(request, runtime)
    return {
        "object": "list",
        "data": [
            {
                "id": runtime.served_model_alias(),
                "object": "model",
                "owned_by": "lightworld-serving",
                "created": int(time.time()),
            }
        ],
    }


@router.get("/v1/tokenizer")
async def tokenizer_info(request: Request) -> dict[str, object]:
    runtime = _get_runtime(request)
    _authorize(request, runtime)
    return runtime.tokenizer_info()


@router.get("/v1/identity")
async def identity(request: Request) -> dict[str, object]:
    """Live proof of LOADED WEIGHTS (distinct from served-name checks)."""
    runtime = _get_runtime(request)
    _authorize(request, runtime)
    return runtime.identity()


@router.get("/health")
async def health(request: Request) -> dict[str, object]:
    runtime = _get_runtime(request)
    return runtime.health()


@router.get("/ready")
async def ready(request: Request) -> JSONResponse:
    runtime = _get_runtime(request)
    ok, payload = runtime.ready()
    return JSONResponse(status_code=200 if ok else 503, content=payload)


@router.get("/v1/stats")
async def stats(request: Request) -> dict[str, object]:
    runtime = _get_runtime(request)
    _authorize(request, runtime)
    return runtime.stats()


@router.post("/v1/generations/{request_id}/cancel")
async def cancel_generation(request_id: str, request: Request) -> dict[str, object]:
    runtime = _get_runtime(request)
    _authorize(request, runtime)
    cancelled = runtime.cancel(request_id)
    if not cancelled:
        raise HTTPException(
            status_code=404, detail=f"no active generation {request_id!r}"
        )
    return {"cancelled": request_id}


def _sse_chunk(
    model: str, request_id: str, delta: dict[str, object], finish_reason: str | None = None
) -> str:
    payload = {
        "id": request_id,
        "object": "chat.completion.chunk",
        "created": int(time.time()),
        "model": model,
        "choices": [
            {"index": 0, "delta": delta, "finish_reason": finish_reason}
        ],
    }
    return f"data: {json.dumps(payload)}\n\n"


async def _stream_chat(
    runtime: ModelServingRuntime,
    body: dict[str, object],
    request: Request,
) -> StreamingResponse:
    raw_messages = body.get("messages")
    messages = [
        {"role": str(m.get("role", "user")), "content": str(m.get("content", ""))}
        for m in (raw_messages if isinstance(raw_messages, list) else [])
        if isinstance(m, dict)
    ]
    if not messages:
        raise HTTPException(status_code=400, detail="messages must be non-empty")
    max_tokens = body.get("max_tokens")
    request_id = f"chatcmpl-{uuid.uuid4()}"
    model = runtime.served_model_alias()
    system = ""
    history: list[dict[str, str]] = []
    user_message = ""
    for message in messages:
        if message["role"] == "system" and not system:
            system = message["content"]
        elif message["role"] == "user":
            if user_message:
                history.append(message)
            else:
                user_message = message["content"]
        else:
            history.append(message)
    try:
        bounded = runtime.build_bounded_context(system, history, user_message)
    except ServingRuntimeError as exc:
        raise HTTPException(status_code=413, detail=str(exc)) from exc

    async def event_stream() -> AsyncIterator[str]:
        disconnect_reported = False
        try:
            yield _sse_chunk(model, request_id, {"role": "assistant", "content": ""})
            async for token in runtime.generate(
                request_id=request_id,
                messages=bounded,
                max_tokens=(
                    int(max_tokens)
                    if isinstance(max_tokens, (int, float))
                    and not isinstance(max_tokens, bool)
                    else None
                ),
            ):
                if await request.is_disconnected():
                    runtime.cancel(request_id)
                    disconnect_reported = True
                    break
                yield _sse_chunk(model, request_id, {"content": token})
            finish = "cancelled" if disconnect_reported else "stop"
            yield _sse_chunk(
                model, request_id, {}, finish_reason=finish
            )
            yield "data: [DONE]\n\n"
        except ServingRuntimeError as exc:
            yield f'data: {json.dumps({"error": {"message": str(exc), "code": 503}})}\n\n'

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.post("/v1/chat/completions")
async def chat_completions(request: Request) -> Response:
    runtime = _get_runtime(request)
    _authorize(request, runtime)
    try:
        body = await request.json()
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="invalid JSON body") from exc
    if not isinstance(body, dict):
        raise HTTPException(status_code=400, detail="body must be a JSON object")
    if body.get("stream") is False:
        # Non-streaming completion: aggregate the stream server-side.
        chunks: list[str] = []
        request_id = f"chatcmpl-{uuid.uuid4()}"
        try:
            bounded_system = ""
            bounded_history: list[dict[str, str]] = []
            bounded_user = ""
            non_stream_raw = body.get("messages")
            for message in [
                {"role": str(m.get("role", "user")), "content": str(m.get("content", ""))}
                for m in (non_stream_raw if isinstance(non_stream_raw, list) else [])
                if isinstance(m, dict)
            ]:
                if message["role"] == "system" and not bounded_system:
                    bounded_system = message["content"]
                elif message["role"] == "user" and not bounded_user:
                    bounded_user = message["content"]
                else:
                    bounded_history.append(message)
            bounded = runtime.build_bounded_context(
                bounded_system, bounded_history, bounded_user
            )
            async for token in runtime.generate(
                request_id=request_id,
                messages=bounded,
                max_tokens=(
                    int(body["max_tokens"])
                    if isinstance(body.get("max_tokens"), (int, float))
                    and not isinstance(body.get("max_tokens"), bool)
                    else None
                ),
            ):
                chunks.append(token)
        except ServingRuntimeError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        content = "".join(chunks)
        return JSONResponse(
            content={
                "id": request_id,
                "object": "chat.completion",
                "created": int(time.time()),
                "model": runtime.served_model_alias(),
                "choices": [
                    {
                        "index": 0,
                        "message": {"role": "assistant", "content": content},
                        "finish_reason": "stop",
                    }
                ],
            }
        )
    return await _stream_chat(runtime, body, request)


def create_serving_app(runtime: ModelServingRuntime, *, api_key: str = "") -> object:
    """Build the STANDALONE serving ASGI app for one runtime.

    Isolation: the app carries ONLY the runtime and (optionally) a serving
    API key - no database, no tenant state, no application settings.
    """
    from fastapi import FastAPI

    app = FastAPI(
        title="Lightworld Isolated Model Serving",
        version="1",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    app.state.serving_runtime = runtime
    app.include_router(router)
    return app
