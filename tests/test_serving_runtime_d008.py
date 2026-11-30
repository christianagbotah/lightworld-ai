"""DIRECTIVE 008 Task 1: isolated local model-serving runtime regressions.

Covers the full runtime contract:
  * genuine artifact loading with loaded-bytes evidence (a name is never
    proof of loaded weights);
  * fail-closed load gates: hash mismatch, oversized artifact, non-finite
    limits;
  * OpenAI-compatible HTTP surface: /v1/models, /v1/tokenizer,
    /v1/identity (the live loaded-weights proof), /health, /ready,
    /v1/stats, SSE chat streaming, non-streaming completion, explicit
    cancellation, API-key enforcement;
  * resource controls: token ceiling, capacity, wall-clock budget;
  * cancellation mid-stream and health counters;
  * context management: bounded history, oversized single message refused;
  * immutable artifact binding: tamper detection after load;
  * gateway integration over a GENUINE loopback uvicorn server: the
    verified LocalOpenWeightGateway consumes /v1/identity to prove the
    serving process genuinely loaded the bound weights (new
    served-loaded-weights evidence tier), and a mismatched identity
    poisons the gateway.

The deterministic artifact-hash engine is used for the pipeline tests; the
transformers engine is exercised only for its fail-closed construction
gates (no model download ever happens in CI).
"""
from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient

from lightworld_ai.gateway.local import LocalGatewayError, LocalOpenWeightGateway
from lightworld_ai.gateway.runtime_manifest import EvidenceTier
from lightworld_ai.serving.app import create_serving_app
from lightworld_ai.serving.engines import (
    ARTIFACT_HASH_ENGINE,
    TRANSFORMERS_ENGINE,
    ArtifactHashEngine,
    ServingEngineError,
    build_engine,
)
from lightworld_ai.serving.runtime import (
    GenerationLimits,
    ModelServingRuntime,
    ServingRuntimeError,
)

_HEX_A = "a" * 64


class SlowArtifactEngine(ArtifactHashEngine):
    """Deterministic engine with a per-token delay for budget tests."""

    def __init__(self, *, delay: float = 0.05, context_window_tokens: int = 4096) -> None:
        super().__init__(context_window_tokens=context_window_tokens)
        self.delay = delay

    async def generate_stream(
        self,
        prompt: str,
        *,
        max_tokens: int,
        should_stop: object | None = None,
    ) -> AsyncIterator[str]:
        emitted = 0
        while emitted < max_tokens:
            if should_stop is not None and should_stop():
                return
            await asyncio.sleep(self.delay)
            yield f"tok{emitted} "
            emitted += 1


def _make_weights(tmp_path: Path, *, size: int = 256) -> tuple[Path, str]:
    """Create a genuine small weights artifact directory + expected hash."""
    import hashlib
    import itertools

    counter = getattr(_make_weights, "_counter", None)
    if counter is None:
        counter = itertools.count()
        _make_weights._counter = counter  # type: ignore[attr-defined]
    weights = tmp_path / f"weights-{next(counter)}"
    weights.mkdir()
    (weights / "model-000.safetensors").write_bytes(b"w" * size)
    digest = hashlib.sha256(b"w" * size).hexdigest()
    combined = hashlib.sha256()
    combined.update(f"model-000.safetensors\x00{size}\x00{digest}\n".encode())
    return weights, combined.hexdigest()


def _make_runtime(
    tmp_path: Path, *, engine: object | None = None, limits: GenerationLimits | None = None
) -> ModelServingRuntime:
    weights, expected = _make_weights(tmp_path)
    runtime = ModelServingRuntime(
        artifact_dir=weights,
        expected_artifact_sha256=expected,
        engine=engine or ArtifactHashEngine(context_window_tokens=64),
        served_model_alias="test-model",
        model_identity="test-identity",
        limits=limits,
    )
    runtime.load()
    return runtime


# ----------------------------------------------------------------------
# Load gates and loaded-weights evidence
# ----------------------------------------------------------------------
def test_engine_load_proves_loaded_weights(tmp_path: Path) -> None:
    runtime = _make_runtime(tmp_path)
    identity = runtime.identity()
    _weights, expected = _make_weights(tmp_path)
    assert identity["artifact_sha256"] == expected
    assert identity["artifact_sha256_source"] == "computed-from-loaded-bytes"
    assert identity["engine"] == ARTIFACT_HASH_ENGINE
    assert identity["engine_is_neural"] is False
    assert identity["file_count"] == 1
    assert identity["total_bytes"] == 256
    assert identity["immutable_binding_intact"] is True


def test_load_refuses_hash_mismatch(tmp_path: Path) -> None:
    weights, _expected = _make_weights(tmp_path)
    runtime = ModelServingRuntime(
        artifact_dir=weights,
        expected_artifact_sha256=_HEX_A,
        engine=ArtifactHashEngine(),
        served_model_alias="m",
        model_identity="m",
    )
    with pytest.raises(ServingRuntimeError, match="verification FAILED"):
        runtime.load()


def test_load_refuses_oversized_artifact(tmp_path: Path) -> None:
    weights, expected = _make_weights(tmp_path, size=4096)
    runtime = ModelServingRuntime(
        artifact_dir=weights,
        expected_artifact_sha256=expected,
        engine=ArtifactHashEngine(),
        served_model_alias="m",
        model_identity="m",
        limits=GenerationLimits(max_artifact_bytes=1024),
    )
    with pytest.raises(ServingRuntimeError, match="resource ceiling"):
        runtime.load()


@pytest.mark.parametrize(
    "limits",
    [
        GenerationLimits(max_concurrent_generations=0),
        GenerationLimits(max_concurrent_generations=-1),
        GenerationLimits(max_tokens_per_generation=0),
        GenerationLimits(generation_timeout_seconds=float("inf")),
        GenerationLimits(generation_timeout_seconds=0),
        GenerationLimits(max_artifact_bytes=float("nan")),
        GenerationLimits(max_artifact_bytes=-5),
    ],
)
def test_non_finite_or_non_positive_limits_refused(
    tmp_path: Path, limits: GenerationLimits
) -> None:
    weights, expected = _make_weights(tmp_path)
    with pytest.raises(ServingRuntimeError):
        ModelServingRuntime(
            artifact_dir=weights,
            expected_artifact_sha256=expected,
            engine=ArtifactHashEngine(),
            served_model_alias="m",
            model_identity="m",
            limits=limits,
        )


def test_double_load_refused(tmp_path: Path) -> None:
    runtime = _make_runtime(tmp_path)
    with pytest.raises(ServingRuntimeError, match="already loaded"):
        runtime.load()


def test_transformers_engine_refuses_without_library(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Fail-closed construction gate: no transformers -> no engine, and
    # NO silent substitution with the deterministic engine.
    import builtins

    real_import = builtins.__import__

    def _fake_import(name: str, *args: object, **kwargs: object):
        if name in ("transformers", "torch"):
            raise ImportError(f"blocked for test: {name}")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", _fake_import)
    with pytest.raises(ServingEngineError, match="refuses to construct"):
        build_engine(TRANSFORMERS_ENGINE)


def test_unknown_engine_kind_refused() -> None:
    with pytest.raises(ServingEngineError, match="unknown engine kind"):
        build_engine("gpt-9000")


# ----------------------------------------------------------------------
# Generation: budgets, cancellation, health counters
# ----------------------------------------------------------------------
async def test_generation_streams_and_completes(tmp_path: Path) -> None:
    runtime = _make_runtime(tmp_path)
    chunks: list[str] = []
    async for token in runtime.generate(
        request_id="r1", messages=[{"role": "user", "content": "hello"}], max_tokens=12
    ):
        chunks.append(token)
    assert chunks, "no tokens streamed"
    stats = runtime.stats()
    assert stats["generations_started"] == 1
    assert stats["generations_completed"] == 1
    assert stats["generations_active"] == 0


async def test_generation_refuses_when_not_loaded(tmp_path: Path) -> None:
    weights, expected = _make_weights(tmp_path)
    runtime = ModelServingRuntime(
        artifact_dir=weights,
        expected_artifact_sha256=expected,
        engine=ArtifactHashEngine(),
        served_model_alias="m",
        model_identity="m",
    )
    with pytest.raises(ServingRuntimeError, match="not loaded"):
        async for _ in runtime.generate(
            request_id="r", messages=[{"role": "user", "content": "x"}]
        ):
            pass


async def test_max_tokens_ceiling_enforced(tmp_path: Path) -> None:
    runtime = _make_runtime(tmp_path)
    with pytest.raises(ServingRuntimeError, match="exceeds the generation ceiling"):
        async for _ in runtime.generate(
            request_id="r", messages=[{"role": "user", "content": "x"}], max_tokens=10**9
        ):
            pass


async def test_cancellation_mid_stream(tmp_path: Path) -> None:
    runtime = _make_runtime(
        tmp_path, engine=SlowArtifactEngine(delay=0.02), limits=None
    )
    received: list[str] = []
    async for token in runtime.generate(
        request_id="cancel-me",
        messages=[{"role": "user", "content": "x"}],
        max_tokens=100,
    ):
        received.append(token)
        if len(received) == 2:
            assert runtime.cancel("cancel-me") is True
    stats = runtime.stats()
    assert stats["generations_cancelled"] == 1
    assert stats["generations_completed"] == 0
    assert len(received) < 100, "cancellation did not stop the stream"


async def test_wall_clock_budget_aborts(tmp_path: Path) -> None:
    runtime = ModelServingRuntime(
        artifact_dir=_make_weights(tmp_path)[0],
        expected_artifact_sha256=_make_weights(tmp_path)[1],
        engine=SlowArtifactEngine(delay=0.5),
        served_model_alias="m",
        model_identity="m",
        limits=GenerationLimits(
            max_tokens_per_generation=50, generation_timeout_seconds=0.3
        ),
    )
    runtime.load()
    with pytest.raises(ServingRuntimeError, match="wall-clock budget"):
        async for _ in runtime.generate(
            request_id="r", messages=[{"role": "user", "content": "x"}], max_tokens=50
        ):
            pass
    assert runtime.stats()["generations_failed"] == 1
    assert runtime.stats()["last_error"]


async def test_capacity_exhausted_refuses_new_generation(tmp_path: Path) -> None:
    runtime = ModelServingRuntime(
        artifact_dir=_make_weights(tmp_path)[0],
        expected_artifact_sha256=_make_weights(tmp_path)[1],
        engine=SlowArtifactEngine(delay=0.1),
        served_model_alias="m",
        model_identity="m",
        limits=GenerationLimits(max_concurrent_generations=1),
    )
    runtime.load()
    seen: list[str] = []

    async def _first() -> None:
        async for token in runtime.generate(
            request_id="hold", messages=[{"role": "user", "content": "x"}], max_tokens=3
        ):
            seen.append(token)

    task = asyncio.create_task(_first())
    await asyncio.sleep(0.05)  # let the first generation register
    with pytest.raises(ServingRuntimeError, match="capacity exhausted"):
        async for _ in runtime.generate(
            request_id="second", messages=[{"role": "user", "content": "y"}]
        ):
            pass
    ok, payload = runtime.ready()
    assert ok is False and payload["reason"] == "generation capacity exhausted"
    await asyncio.wait_for(task, timeout=10)
    # Capacity released after completion.
    ok, _payload = runtime.ready()
    assert ok is True


# ----------------------------------------------------------------------
# Context management
# ----------------------------------------------------------------------
def test_context_management_truncates_old_history(tmp_path: Path) -> None:
    runtime = _make_runtime(tmp_path)
    history = [
        {"role": "user", "content": f"turn {i} " + "word " * 30}
        for i in range(20)
    ]
    bounded = runtime.build_bounded_context(
        "be brief", history, "final question"
    )
    contents = [m["content"] for m in bounded]
    assert contents[-1] == "final question"
    assert contents[0] == "be brief"
    assert len(bounded) < len(history) + 2, "history was not truncated"


def test_oversized_single_message_refused(tmp_path: Path) -> None:
    runtime = _make_runtime(tmp_path)  # window = 64 tokens
    with pytest.raises(ServingRuntimeError, match="exceeds the context window"):
        runtime.build_bounded_context("", [], "word " * 200)


async def test_prompt_over_window_refused_at_generation(tmp_path: Path) -> None:
    runtime = _make_runtime(tmp_path)
    with pytest.raises(ServingRuntimeError, match="context window"):
        async for _ in runtime.generate(
            request_id="r", messages=[{"role": "user", "content": "word " * 200}]
        ):
            pass


# ----------------------------------------------------------------------
# Immutable artifact binding
# ----------------------------------------------------------------------
def test_structural_tamper_breaks_readiness(tmp_path: Path) -> None:
    weights, expected = _make_weights(tmp_path)
    runtime = ModelServingRuntime(
        artifact_dir=weights,
        expected_artifact_sha256=expected,
        engine=ArtifactHashEngine(),
        served_model_alias="m",
        model_identity="m",
    )
    runtime.load()
    ok, _payload = runtime.ready()
    assert ok is True
    (weights / "model-000.safetensors").write_bytes(b"x" * 512)  # resized
    ok, payload = runtime.ready()
    assert ok is False
    assert "immutable artifact binding is broken" in str(payload["reason"])
    assert runtime.reverify_hash() is False


def test_same_size_rewrite_caught_by_full_rehash(tmp_path: Path) -> None:
    """Stat-level monitoring cannot see a same-size rewrite inside one
    filesystem mtime tick; the FULL re-hash tier catches it and the
    poisoning is sticky (fail-closed, never silently recovered)."""
    weights, expected = _make_weights(tmp_path)
    runtime = ModelServingRuntime(
        artifact_dir=weights,
        expected_artifact_sha256=expected,
        engine=ArtifactHashEngine(),
        served_model_alias="m",
        model_identity="m",
    )
    runtime.load()
    (weights / "model-000.safetensors").write_bytes(b"x" * 256)  # same size
    # The stat tier may or may not see this depending on mtime granularity;
    # the FULL re-hash tier must catch it regardless.
    assert runtime.reverify_hash() is False
    ok, _payload = runtime.ready()
    assert ok is False
    # Sticky: a stat pass afterwards does not clear the poisoning.
    assert runtime.verify_immutability() is False


def test_removed_artifact_file_breaks_readiness(tmp_path: Path) -> None:
    weights, expected = _make_weights(tmp_path)
    runtime = ModelServingRuntime(
        artifact_dir=weights,
        expected_artifact_sha256=expected,
        engine=ArtifactHashEngine(),
        served_model_alias="m",
        model_identity="m",
    )
    runtime.load()
    (weights / "model-000.safetensors").unlink()
    ok, payload = runtime.ready()
    assert ok is False and payload["reason"]


async def test_generation_refused_after_tamper(tmp_path: Path) -> None:
    weights, expected = _make_weights(tmp_path)
    runtime = ModelServingRuntime(
        artifact_dir=weights,
        expected_artifact_sha256=expected,
        engine=ArtifactHashEngine(),
        served_model_alias="m",
        model_identity="m",
    )
    runtime.load()
    runtime.verify_immutability()
    (weights / "extra.safetensors").write_bytes(b"new-file")
    runtime.verify_immutability()
    with pytest.raises(ServingRuntimeError):
        async for _ in runtime.generate(
            request_id="r", messages=[{"role": "user", "content": "x"}]
        ):
            pass


# ----------------------------------------------------------------------
# HTTP surface (ASGI, in-process)
# ----------------------------------------------------------------------
async def _client_for(runtime: ModelServingRuntime, *, key: str = "") -> AsyncClient:
    app = create_serving_app(runtime)
    transport = ASGITransport(app=app)
    headers = {"Authorization": f"Bearer {key}"} if key else {}
    return AsyncClient(transport=transport, base_url="http://testserver", headers=headers)


async def test_http_identity_models_tokenizer_health(tmp_path: Path) -> None:
    weights, expected = _make_weights(tmp_path)
    runtime = ModelServingRuntime(
        artifact_dir=weights,
        expected_artifact_sha256=expected,
        engine=ArtifactHashEngine(context_window_tokens=64),
        served_model_alias="test-model",
        model_identity="test-identity",
        tokenizer_revision="rev-1",
        # tokenizer_sha256 deliberately NOT configured: the deterministic
        # reference engine cannot evidence tokenizer content, and a
        # configured expectation without evidence must fail closed (see
        # test_tokenizer_expectation_requires_engine_evidence below).
    )
    runtime.load()
    async with await _client_for(runtime) as client:
        models = (await client.get("/v1/models")).json()
        assert models["data"][0]["id"] == "test-model"
        identity = (await client.get("/v1/identity")).json()
        assert identity["artifact_sha256"] == expected
        assert identity["artifact_sha256_source"] == "computed-from-loaded-bytes"
        assert identity["tokenizer_revision"] == "rev-1"
        tokenizer = (await client.get("/v1/tokenizer")).json()
        assert tokenizer["revision"] == "rev-1"
        assert tokenizer["context_window_tokens"] == 64
        assert tokenizer["token_counter_kind"] == "whitespace-approximation"
        health = (await client.get("/health")).json()
        assert health["status"] == "alive" and health["loaded"] is True
        ready = await client.get("/ready")
        assert ready.status_code == 200
        stats = (await client.get("/v1/stats")).json()
        assert stats["engine_kind"] == ARTIFACT_HASH_ENGINE
        assert stats["generations_started"] == 0


async def test_http_not_ready_when_unloaded(tmp_path: Path) -> None:
    weights, expected = _make_weights(tmp_path)
    runtime = ModelServingRuntime(
        artifact_dir=weights,
        expected_artifact_sha256=expected,
        engine=ArtifactHashEngine(),
        served_model_alias="m",
        model_identity="m",
    )
    async with await _client_for(runtime) as client:
        response = await client.get("/ready")
        assert response.status_code == 503
        assert response.json()["reason"] == "no artifact loaded"
        # Identity is honest about not being loaded.
        identity = (await client.get("/v1/identity")).json()
        assert identity["artifact_sha256"] == ""
        assert identity["artifact_sha256_source"] == "not-loaded"


async def test_http_api_key_enforced(tmp_path: Path) -> None:
    weights, expected = _make_weights(tmp_path)
    runtime = ModelServingRuntime(
        artifact_dir=weights,
        expected_artifact_sha256=expected,
        engine=ArtifactHashEngine(),
        served_model_alias="m",
        model_identity="m",
        api_key="secret-key",
    )
    runtime.load()
    app = create_serving_app(runtime)
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://ts") as anon:
        assert (await anon.get("/v1/models")).status_code == 401
        assert (await anon.get("/v1/identity")).status_code == 401
        # Health stays open for load balancers.
        assert (await anon.get("/health")).status_code == 200
    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://ts",
        headers={"Authorization": "Bearer secret-key"},
    ) as authed:
        assert (await authed.get("/v1/models")).status_code == 200


async def test_http_chat_completion_streaming(tmp_path: Path) -> None:
    runtime = _make_runtime(tmp_path)
    async with await _client_for(runtime) as client:
        response = await client.post(
            "/v1/chat/completions",
            json={
                "model": "test-model",
                "stream": True,
                "max_tokens": 12,
                "messages": [{"role": "user", "content": "hello"}],
            },
        )
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/event-stream")
        body = response.text
        assert "data: [DONE]" in body
        chunks = [
            json.loads(line.removeprefix("data: ").strip())
            for line in body.splitlines()
            if line.startswith("data:") and "[DONE]" not in line
        ]
        assert chunks and chunks[0]["model"] == "test-model"
        content = "".join(
            c["choices"][0]["delta"].get("content", "")
            for c in chunks
            if c["choices"][0]["delta"]
        )
        assert content, "streamed no content"
        assert chunks[-1]["choices"][0]["finish_reason"] == "stop"
    assert runtime.stats()["generations_completed"] == 1


async def test_http_chat_completion_non_streaming(tmp_path: Path) -> None:
    runtime = _make_runtime(tmp_path)
    async with await _client_for(runtime) as client:
        response = await client.post(
            "/v1/chat/completions",
            json={
                "model": "test-model",
                "stream": False,
                "max_tokens": 12,
                "messages": [{"role": "user", "content": "hello"}],
            },
        )
        assert response.status_code == 200
        payload = response.json()
        assert payload["object"] == "chat.completion"
        assert payload["choices"][0]["message"]["content"]


async def test_http_chat_completion_bad_requests(tmp_path: Path) -> None:
    runtime = _make_runtime(tmp_path)
    async with await _client_for(runtime) as client:
        empty = await client.post(
            "/v1/chat/completions", json={"model": "test-model", "messages": []}
        )
        assert empty.status_code == 400
        huge = await client.post(
            "/v1/chat/completions",
            json={
                "messages": [{"role": "user", "content": "word " * 400}],
            },
        )
        assert huge.status_code == 413


async def test_http_cancel_unknown_generation(tmp_path: Path) -> None:
    runtime = _make_runtime(tmp_path)
    async with await _client_for(runtime) as client:
        response = await client.post("/v1/generations/nope/cancel")
        assert response.status_code == 404


async def test_http_unauthorized_key_on_cancel(tmp_path: Path) -> None:
    weights, expected = _make_weights(tmp_path)
    runtime = ModelServingRuntime(
        artifact_dir=weights,
        expected_artifact_sha256=expected,
        engine=ArtifactHashEngine(),
        served_model_alias="m",
        model_identity="m",
        api_key="k",
    )
    runtime.load()
    async with await _client_for(runtime) as client:
        assert (
            await client.post("/v1/generations/x/cancel")
        ).status_code == 401


# ----------------------------------------------------------------------
# Gateway integration over a genuine loopback uvicorn server
# ----------------------------------------------------------------------
async def test_gateway_consumes_identity_proof_over_loopback(
    tmp_path: Path,
) -> None:
    import uvicorn

    weights, expected = _make_weights(tmp_path, size=512)
    runtime = ModelServingRuntime(
        artifact_dir=weights,
        expected_artifact_sha256=expected,
        engine=ArtifactHashEngine(context_window_tokens=256),
        served_model_alias="test-model",
        model_identity="test-identity",
        tokenizer_revision="rev-1",
    )
    runtime.load()
    app = create_serving_app(runtime)
    config = uvicorn.Config(app, host="127.0.0.1", port=0, log_level="warning")
    server = uvicorn.Server(config)
    task = asyncio.create_task(server.serve())
    while not server.started:
        await asyncio.sleep(0.05)
    port = server.servers[0].sockets[0].getsockname()[1]
    endpoint = f"http://127.0.0.1:{port}"
    try:
        gateway = LocalOpenWeightGateway(
            endpoint=endpoint,
            model_identity="test-identity",
            model_version="v1",
            artifact_sha256=expected,
            tokenizer_revision="rev-1",
            runtime_config_sha256=_HEX_A,
            served_model_alias="test-model",
        )
        assert await gateway.verify_served_model() == "test-model"
        evidence = await gateway.verify_loaded_weights()
        assert evidence["available"] is True
        assert evidence["matched"] is True
        assert evidence["engine"] == ARTIFACT_HASH_ENGINE
        report = gateway.verification_report()
        tiers = [str(c.tier) for c in report.checks]
        assert str(EvidenceTier.SERVED_LOADED_WEIGHTS) in tiers
        # generate() works through the full loopback path.
        events = []
        async for event in gateway.generate(
            "hello", context=[], history=[]
        ):
            events.append(event)
        assert any(type(event).__name__ == "DeltaEvent" for event in events)
    finally:
        server.should_exit = True
        await asyncio.wait_for(task, timeout=10)


async def test_gateway_poisoned_by_identity_mismatch(tmp_path: Path) -> None:
    import uvicorn

    weights, expected = _make_weights(tmp_path, size=512)
    runtime = ModelServingRuntime(
        artifact_dir=weights,
        expected_artifact_sha256=expected,
        engine=ArtifactHashEngine(context_window_tokens=256),
        served_model_alias="test-model",
        model_identity="test-identity",
    )
    runtime.load()
    app = create_serving_app(runtime)
    config = uvicorn.Config(app, host="127.0.0.1", port=0, log_level="warning")
    server = uvicorn.Server(config)
    task = asyncio.create_task(server.serve())
    while not server.started:
        await asyncio.sleep(0.05)
    port = server.servers[0].sockets[0].getsockname()[1]
    endpoint = f"http://127.0.0.1:{port}"
    try:
        # Gateway bound to a DIFFERENT artifact hash than the server loaded.
        gateway = LocalOpenWeightGateway(
            endpoint=endpoint,
            model_identity="test-identity",
            model_version="v1",
            artifact_sha256=_HEX_A,  # not what the runtime loaded
            tokenizer_revision="rev-1",
            runtime_config_sha256=_HEX_A,
            served_model_alias="test-model",
        )
        await gateway.verify_served_model()
        evidence = await gateway.verify_loaded_weights()
        assert evidence["available"] is True
        assert evidence["matched"] is False
        with pytest.raises(LocalGatewayError, match="refuses this gateway"):
            async for _ in gateway.generate("hello", context=[], history=[]):
                pass
    finally:
        server.should_exit = True
        await asyncio.wait_for(task, timeout=10)


async def test_gateway_identity_absent_is_honest(tmp_path: Path) -> None:
    """A plain third-party server without /v1/identity stays usable and
    reports the loaded-weights proof as honestly unavailable."""

    async def _serve_identity_absent(reader, writer) -> None:
        await reader.readline()
        while (await reader.readline()).strip():
            pass
        writer.write(
            b"HTTP/1.1 404 Not Found\r\ncontent-length: 0\r\n\r\n"
        )
        await writer.drain()
        writer.close()

    server = await asyncio.start_server(_serve_identity_absent, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    gateway = LocalOpenWeightGateway(
        endpoint=f"http://127.0.0.1:{port}",
        model_identity="m",
        model_version="v1",
        artifact_sha256=_HEX_A,
        tokenizer_revision="rev",
        runtime_config_sha256=_HEX_A,
    )
    evidence = await gateway.verify_loaded_weights()
    assert evidence["available"] is False
    assert "/v1/identity" in str(evidence["reason"])
    server.close()
    await server.wait_closed()
