"""DIRECTIVE 011 recovery integration - llama.cpp engine contract tests.

Offline tests for the genuine llama.cpp serving engine. A stub FastAPI
app stands in for llama-server (attach mode) so the contract is verified
without the binary; a real SUBPROCESS spawn lifecycle is covered with a
stand-in executable. Nothing here fabricates model capability - the
stubs are honestly labelled stubs and only exercise the ENGINE plumbing
(streaming, cancellation, verification, budgets, lifecycle).

The genuine end-to-end journey with the real llama.cpp binary and the
Qwen3-4B Q4_K_M GGUF is executed by scripts/qwen34b_llamacpp_journey.py
and recorded under deploy/staging_journey/.
"""
from __future__ import annotations

import asyncio
import json
import stat
import threading
import time
from pathlib import Path
from typing import Any

import pytest
import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, StreamingResponse

from lightworld_ai.gateway.weight_verification import hash_weight_files
from lightworld_ai.serving.engines import (
    LLAMACPP_ENGINE,
    ServingEngineError,
    build_engine,
)
from lightworld_ai.serving.llamacpp import LlamaCppEngine
from lightworld_ai.serving.runtime import (
    GenerationLimits,
    ModelServingRuntime,
    ServingRuntimeError,
)

# A stand-in subprocess "llama-server": stdlib-only HTTP server with the
# exact endpoint surface the engine uses (/health, /props, /tokenize,
# /v1/chat/completions SSE). It ignores the model argv except --port.
_SPAWN_STUB_SCRIPT = """#!/usr/bin/env python3
import json
import sys

if "--version" in sys.argv:
    print("stub llama-server 1.0 (test stand-in)")
    raise SystemExit(0)

port = int(sys.argv[sys.argv.index("--port") + 1])
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _auth_ok(self):
        return self.headers.get("Authorization", "").startswith("Bearer ")

    def _json(self, code, payload):
        data = json.dumps(payload).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path == "/health":
            self._json(200, {"status": "ok"})
        elif self.path == "/props":
            if not self._auth_ok():
                return self._json(401, {"error": "auth"})
            self._json(200, {"chat_template": "stub-template", "model_path": "stub.gguf"})
        else:
            self._json(404, {"error": "unknown path"})

    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0"))
        body = json.loads(self.rfile.read(length) or b"{}")
        if not self._auth_ok():
            return self._json(401, {"error": "auth"})
        if self.path == "/tokenize":
            self._json(200, {"tokens": body.get("content", "").split()})
        elif self.path == "/v1/chat/completions":
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            for piece in ["Al", "pha"]:
                data = {"choices": [{"delta": {"content": piece}, "index": 0}]}
                self.wfile.write(f"data: {json.dumps(data)}\\n\\n".encode())
                self.wfile.flush()
            self.wfile.write(b"data: [DONE]\\n\\n")
            self.wfile.flush()
        else:
            self._json(404, {"error": "unknown path"})


ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()
"""


class _StubLlamaServer:
    """FastAPI stand-in for llama-server (attach-mode test double)."""

    def __init__(self, chunks: list[Any] | None = None) -> None:
        self.chunks: list[Any] = chunks if chunks is not None else ["Hello", " world", "!"]
        self.chat_requests: list[dict[str, Any]] = []
        self.disconnects = 0
        app = FastAPI()

        @app.get("/health")
        async def health() -> dict[str, str]:
            return {"status": "ok"}

        @app.get("/props")
        async def props(request: Request) -> Any:
            if not self._auth_ok(request):
                return JSONResponse(status_code=401, content={"error": "auth"})
            return {"chat_template": "stub-template", "model_path": "stub.gguf"}

        @app.post("/tokenize")
        async def tokenize(request: Request) -> Any:
            if not self._auth_ok(request):
                return JSONResponse(status_code=401, content={"error": "auth"})
            payload = await request.json()
            return {"tokens": str(payload.get("content", "")).split()}

        @app.post("/v1/chat/completions")
        async def completions(request: Request) -> Any:
            if not self._auth_ok(request):
                return JSONResponse(status_code=401, content={"error": "auth"})
            payload = await request.json()
            self.chat_requests.append(
                {"body": payload, "authorized": self._auth_ok(request)}
            )
            return StreamingResponse(
                self._sse(), media_type="text/event-stream"
            )

        self.app = app
        self.server: uvicorn.Server | None = None
        self.thread: threading.Thread | None = None
        self.port = 0

    @staticmethod
    def _auth_ok(request: Request) -> bool:
        return str(request.headers.get("Authorization", "")).startswith("Bearer ")

    async def _sse(self) -> Any:
        try:
            for piece in self.chunks:
                await asyncio.sleep(0.01)
                if isinstance(piece, dict):
                    delta: dict[str, Any] = dict(piece)
                else:
                    delta = {"content": str(piece)}
                data = {"choices": [{"delta": delta, "index": 0}]}
                yield f"data: {json.dumps(data)}\n\n"
            yield "data: [DONE]\n\n"
        except asyncio.CancelledError:
            # The engine closed the connection (cancellation path); this is
            # the observable server-side abort signal.
            self.disconnects += 1
            raise

    def start(self) -> None:
        config = uvicorn.Config(self.app, host="127.0.0.1", port=0, log_level="warning")
        self.server = uvicorn.Server(config)
        self.thread = threading.Thread(target=self.server.run, daemon=True)
        self.thread.start()
        deadline = time.monotonic() + 10.0
        while time.monotonic() < deadline:
            if self.server.started and self.server.servers:
                sock = self.server.servers[0].sockets[0]
                self.port = sock.getsockname()[1]
                return
            time.sleep(0.02)
        raise RuntimeError("stub llama-server did not start")

    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def stop(self) -> None:
        if self.server is not None:
            self.server.should_exit = True
        if self.thread is not None:
            self.thread.join(timeout=5.0)


@pytest.fixture()
def stub_server():
    server = _StubLlamaServer()
    server.start()
    try:
        yield server
    finally:
        server.stop()


def _make_artifact(tmp_path: Path, *, count: int = 1) -> Path:
    artifact = tmp_path / "artifact"
    artifact.mkdir()
    for index in range(count):
        name = "Qwen3-4B-Q4_K_M.gguf" if index == 0 else f"extra-{index}.gguf"
        (artifact / name).write_bytes(b"GGUF-stub-bytes" + str(index).encode())
    return artifact


def _expected_hash(artifact: Path) -> str:
    return str(hash_weight_files(artifact)["combined_sha256"])


def _engine(server: _StubLlamaServer, **kwargs: Any) -> LlamaCppEngine:
    return LlamaCppEngine(base_url=server.url(), **kwargs)


# ----------------------------------------------------------------------
# Loading, verification, identity.
# ----------------------------------------------------------------------
async def test_load_evidence_matches_independent_gateway_hash(
    stub_server, tmp_path
) -> None:
    artifact = _make_artifact(tmp_path)
    engine = _engine(stub_server)
    evidence = engine.load(artifact)
    assert evidence.engine_kind == LLAMACPP_ENGINE
    assert evidence.file_count == 1
    assert evidence.artifact_read_mode == "streaming-chunked"
    assert evidence.tokenizer_sha256 == ""
    # THE integration contract: the engine's loaded-bytes evidence is
    # byte-for-byte comparable with the gateway's independent on-disk
    # verification (same canonical record set, .gguf is a weight suffix).
    assert evidence.combined_sha256 == _expected_hash(artifact)
    assert engine.last_template_mode == "gguf-embedded-chat-template"
    assert engine.server_identity["server_mode"] == "attach-external"
    engine.unload()


async def test_runtime_refuses_mismatched_manifest_hash(stub_server, tmp_path) -> None:
    artifact = _make_artifact(tmp_path)
    engine = _engine(stub_server)
    runtime = ModelServingRuntime(
        artifact_dir=artifact,
        expected_artifact_sha256="0" * 64,
        engine=engine,
        served_model_alias="stub",
        model_identity="stub-identity",
        limits=GenerationLimits(),
    )
    with pytest.raises(ServingRuntimeError, match="artifact verification FAILED"):
        runtime.load()


async def test_no_gguf_refuses_and_ambiguous_gguf_refuses(
    stub_server, tmp_path
) -> None:
    empty = tmp_path / "empty"
    empty.mkdir()
    with pytest.raises(ServingEngineError, match=r"no \.gguf artifact"):
        _engine(stub_server).load(empty)
    ambiguous = _make_artifact(tmp_path, count=2)
    with pytest.raises(ServingEngineError, match="ambiguous artifact"):
        _engine(stub_server).load(ambiguous)


# ----------------------------------------------------------------------
# Streaming, template policy, special-token removal, counting.
# ----------------------------------------------------------------------
async def test_generate_stream_passthrough_with_template_policy(
    stub_server, tmp_path
) -> None:
    engine = _engine(stub_server)
    engine.load(_make_artifact(tmp_path))
    collected = ""
    async for piece in engine.generate_stream("ping", max_tokens=32):
        collected += piece
    assert collected == "Hello world!"
    body = stub_server.chat_requests[0]["body"]
    assert body["messages"] == [{"role": "user", "content": "ping"}]
    assert body["stream"] is True
    assert body["temperature"] == 0.0
    assert body["max_tokens"] == 32
    assert body["chat_template_kwargs"] == {"enable_thinking": False}
    assert stub_server.chat_requests[0]["authorized"] is True
    engine.unload()


async def test_special_token_removal_including_split_boundaries(tmp_path) -> None:
    server = _StubLlamaServer(
        chunks=["An", "swer<|im_", "end|> done", "<|im_end|>"]
    )
    server.start()
    try:
        engine = _engine(server)
        engine.load(_make_artifact(tmp_path))
        collected = ""
        async for piece in engine.generate_stream("x", max_tokens=64):
            collected += piece
        assert collected == "Answer done"  # both control tokens are gone
        assert engine.special_tokens_stripped == 2
        engine.unload()
    finally:
        server.stop()


async def test_reasoning_content_is_counted_not_yielded(tmp_path) -> None:
    server = _StubLlamaServer(
        chunks=[
            {"reasoning_content": "internal thought 1"},
            {"content": "Visible"},
            {"reasoning_content": "internal thought 2"},
            {"content": " answer"},
        ]
    )
    server.start()
    try:
        engine = _engine(server)
        engine.load(_make_artifact(tmp_path))
        collected = ""
        async for piece in engine.generate_stream("x", max_tokens=64):
            collected += piece
        assert collected == "Visible answer"
        assert engine.reasoning_chunks_dropped == 2
        engine.unload()
    finally:
        server.stop()


async def test_token_count_uses_the_real_endpoint(stub_server, tmp_path) -> None:
    engine = _engine(stub_server)
    engine.load(_make_artifact(tmp_path))
    assert engine.token_count("a b c d") == 4
    engine.unload()


# ----------------------------------------------------------------------
# Cancellation (server-side abort) and lifecycle.
# ----------------------------------------------------------------------
async def test_cancellation_closes_stream_and_aborts_server(stub_server, tmp_path) -> None:
    engine = _engine(stub_server)
    engine.load(_make_artifact(tmp_path))
    collected: list[str] = []
    stop_after_first = {"armed": False}

    def should_stop() -> bool:
        return stop_after_first["armed"]

    async for piece in engine.generate_stream("x", max_tokens=64, should_stop=should_stop):
        collected.append(piece)
        stop_after_first["armed"] = True
    assert collected == ["Hello"]
    deadline = time.monotonic() + 5.0
    while stub_server.disconnects < 1 and time.monotonic() < deadline:
        await asyncio.sleep(0.05)
    assert stub_server.disconnects >= 1
    engine.unload()


async def test_unload_then_refuses_and_double_load_refuses(
    stub_server, tmp_path
) -> None:
    artifact = _make_artifact(tmp_path)
    engine = _engine(stub_server)
    engine.load(artifact)
    with pytest.raises(ServingEngineError, match="already loaded"):
        engine.load(artifact)
    engine.unload()
    with pytest.raises(ServingEngineError, match="has not loaded the artifact"):
        async for _piece in engine.generate_stream("x", max_tokens=8):
            pass


async def test_spawn_mode_fail_closed_when_server_dies(tmp_path) -> None:
    dead = tmp_path / "dead-server.sh"
    dead.write_text("#!/bin/sh\nexit 1\n")
    dead.chmod(dead.stat().st_mode | stat.S_IEXEC)
    engine = LlamaCppEngine(
        server_bin=dead,
        port=8022,
        startup_timeout_seconds=5.0,
        request_timeout_seconds=5.0,
    )
    with pytest.raises(ServingEngineError, match="exited before becoming healthy"):
        engine.load(_make_artifact(tmp_path))


async def test_spawn_mode_full_lifecycle_with_real_subprocess(tmp_path) -> None:
    stub_bin = tmp_path / "stub-llama-server.py"
    stub_bin.write_text(_SPAWN_STUB_SCRIPT)
    stub_bin.chmod(stub_bin.stat().st_mode | stat.S_IEXEC)
    engine = LlamaCppEngine(
        server_bin=stub_bin,
        port=8033,
        startup_timeout_seconds=20.0,
        request_timeout_seconds=10.0,
    )
    evidence = engine.load(_make_artifact(tmp_path))
    assert evidence.engine_kind == LLAMACPP_ENGINE
    assert engine.server_identity["server_mode"] == "spawned-llama-server"
    assert engine.server_identity["server_version"].startswith("stub")
    assert engine.process_alive is True
    collected = ""
    async for piece in engine.generate_stream("hi", max_tokens=8):
        collected += piece
    assert collected == "Alpha"
    assert engine.token_count("q w e") == 3
    process = engine._process
    engine.unload()
    assert engine.process_alive is False
    assert process is not None and process.poll() is not None


# ----------------------------------------------------------------------
# Runtime-level integration and budgets.
# ----------------------------------------------------------------------
async def test_runtime_end_to_end_streaming_and_context_refusal(
    stub_server, tmp_path
) -> None:
    artifact = _make_artifact(tmp_path)
    engine = _engine(stub_server, context_window_tokens=4096)
    runtime = ModelServingRuntime(
        artifact_dir=artifact,
        expected_artifact_sha256=_expected_hash(artifact),
        engine=engine,
        served_model_alias="qwen3-4b-q4km-stub",
        model_identity="stub-identity",
        limits=GenerationLimits(),
    )
    runtime.load()
    collected = ""
    async for piece in runtime.generate(
        request_id="t1",
        messages=[{"role": "user", "content": "hello"}],
        max_tokens=16,
    ):
        collected += piece
    assert collected == "Hello world!"
    assert runtime.stats()["generations_completed"] == 1
    # Context management: a single oversized message is refused honestly
    # (stub tokenizer counts whitespace words).
    huge = " ".join(["word"] * 5000)
    with pytest.raises(ServingRuntimeError, match=r"exceeds the context window"):
        runtime.build_bounded_context("", [], huge)
    engine.unload()


def test_build_engine_llamacpp_and_unknown_kind() -> None:
    engine = build_engine(
        LLAMACPP_ENGINE,
        base_url="http://127.0.0.1:9",
        context_window_tokens=2048,
        threads=1,
    )
    assert isinstance(engine, LlamaCppEngine)
    assert engine.context_window_tokens == 2048
    with pytest.raises(ServingEngineError, match="unknown engine kind"):
        build_engine("not-a-real-engine")


def test_engine_requires_server_bin_or_base_url() -> None:
    with pytest.raises(ServingEngineError, match="cannot reach any llama-server"):
        LlamaCppEngine()
    with pytest.raises(ServingEngineError, match="not both"):
        LlamaCppEngine(server_bin="/bin/true", base_url="http://127.0.0.1:9")
