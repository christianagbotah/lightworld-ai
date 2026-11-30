"""DIRECTIVE 008 addendum C: GENUINE open-weight inference regressions.

These tests execute REAL transformers inference on CPU against a tiny
locally-built model artifact (no hub access: OFFLINE env vars are forced).
They run wherever ``torch`` + ``transformers`` + ``safetensors`` are
installed (the genuine-AI hosted CI job and provisioned dev hosts) and
skip with an explicit reason elsewhere - the fail-closed construction
gates without the libraries are covered separately in
``test_serving_runtime_d008.py``.

Covers the addendum C corrections:

* CONSISTENT artifact hashing: the engine's loaded-bytes combined hash
  covers the WEIGHT files only - exactly the set the gateway's
  ``hash_weight_files`` verifies - so a STANDARD snapshot (safetensors
  weights + tokenizer/config JSON) passes the runtime identity
  comparison (the old weights+JSON hashing made standard snapshots
  fail it).
* SEPARATE tokenizer verification: the tokenizer artifact hash is
  computed independently and never mixed into the weight hash; the
  runtime refuses a configured tokenizer expectation the engine cannot
  evidence.
* OFFLINE-ONLY loading and DISABLED remote code: loads are performed
  with ``local_files_only=True``/``trust_remote_code=False`` (asserted
  on the actual from_pretrained call).
* SAFETENSORS enforcement: pickle-format weight files are refused.
* GENUINE token streaming: chunks are yielded as the model generates
  (``TextIteratorStreamer``), and the streamed concatenation equals the
  non-streaming generation.
* EFFECTIVE cancellation: a ``should_stop`` hook stops the generation
  compute (StoppingCriteria inside the generate loop) - far fewer than
  the requested tokens are produced.
"""
from __future__ import annotations

import asyncio
import os
from pathlib import Path

import pytest

torch = pytest.importorskip("torch", reason="genuine inference needs torch")
transformers = pytest.importorskip(
    "transformers", reason="genuine inference needs transformers"
)
pytest.importorskip("safetensors", reason="safetensors weights format required")

from lightworld_ai.gateway.weight_verification import (  # noqa: E402
    hash_tokenizer_files,
    hash_weight_files,
)
from lightworld_ai.serving.engines import (  # noqa: E402
    TRANSFORMERS_ENGINE,
    LoadedArtifactEvidence,
    ServingEngineError,
    TransformersEngine,
    build_engine,
)
from lightworld_ai.serving.runtime import (  # noqa: E402
    ModelServingRuntime,
    ServingRuntimeError,
)

# Force absolute offline discipline for the whole module.
os.environ.setdefault("HF_HUB_OFFLINE", "1")
os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")


# ----------------------------------------------------------------------
# Tiny genuine model artifact built locally (never downloaded).
# ----------------------------------------------------------------------
def _build_tiny_model_artifact(directory: Path) -> Path:
    """Build a tiny GPT-2-style snapshot with safetensors + tokenizer.

    A 2-layer, 64-hidden model over a small vocabulary keeps CPU load
    fast while being a REAL pretrained-weight container: the LoRA-free
    weights genuinely generate text through transformers.
    """
    from tokenizers import Tokenizer, decoders, models, pre_tokenizers

    # A byte-level BPE-free simple tokenizer: word-level vocab built from
    # a fixed corpus (deterministic, saved as tokenizer.json).
    vocab_tokens = [
        "<pad>", "<s>", "</s>", "<unk>", "the", "lightworld", "model",
        "genuine", "inference", "streams", "tokens", "answer", "is",
        "forty", "two", "hello", "world", "test", "a", "b", "c", "d",
        "e", "f", "g", "h", "i", "j", "k", "l", "m", "n", "o", "p",
    ]
    vocab = {token: idx for idx, token in enumerate(vocab_tokens)}
    # WordLevel + WordPiece decoder: decoded text joins with spaces, so
    # the TextIteratorStreamer's word-boundary flushing yields a chunk per
    # generated word (genuine incremental streaming, observable in tests).
    tok = Tokenizer(models.WordLevel(vocab=vocab, unk_token="<unk>"))
    tok.pre_tokenizer = pre_tokenizers.Whitespace()
    tok.decoder = decoders.WordPiece()
    directory.mkdir(parents=True, exist_ok=True)
    tok.save(str(directory / "tokenizer.json"))

    from transformers import PreTrainedTokenizerFast

    tokenizer = PreTrainedTokenizerFast(
        tokenizer_file=str(directory / "tokenizer.json"),
        unk_token="<unk>",
        pad_token="<pad>",
        bos_token="<s>",
        eos_token="</s>",
    )
    tokenizer.save_pretrained(str(directory))

    config = transformers.GPT2Config(
        vocab_size=len(vocab),
        n_positions=64,
        n_embd=32,
        n_layer=2,
        n_head=2,
        bos_token_id=1,
        eos_token_id=2,
        pad_token_id=0,
    )
    model = transformers.GPT2LMHeadModel(config)
    # Deterministic "pretrained" weights (a real tensor payload, not random
    # identity: seed fixed, weights saved through safetensors).
    torch.manual_seed(20261130)
    with torch.no_grad():
        for parameter in model.parameters():
            parameter.copy_(
                torch.randn(parameter.shape) * 0.02
            )
    model.save_pretrained(str(directory), safe_serialization=True)
    return directory


@pytest.fixture(scope="module")
def tiny_artifact(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return _build_tiny_model_artifact(
        tmp_path_factory.mktemp("genuine-artifact") / "tiny-model"
    )


# ----------------------------------------------------------------------
# Consistent hashing + separate tokenizer verification.
# ----------------------------------------------------------------------
class TestConsistentArtifactHashing:
    def test_standard_snapshot_passes_identity_comparison(
        self, tiny_artifact: Path
    ) -> None:
        """The addendum C headline: a STANDARD snapshot (weights + JSON)
        must produce engine evidence identical to the independent
        on-disk weight verification."""
        engine = TransformersEngine(context_window_tokens=64)
        evidence = engine.load(tiny_artifact)
        on_disk = hash_weight_files(tiny_artifact)
        assert evidence.combined_sha256 == str(on_disk["combined_sha256"])
        assert evidence.file_count == int(str(on_disk["file_count"]))
        assert evidence.total_bytes == int(str(on_disk["total_bytes"]))

    def test_tokenizer_hash_is_separate_and_matches_independent_hash(
        self, tiny_artifact: Path
    ) -> None:
        engine = TransformersEngine(context_window_tokens=64)
        evidence = engine.load(tiny_artifact)
        tokenizer_on_disk = hash_tokenizer_files(tiny_artifact)
        assert (
            evidence.tokenizer_sha256
            == str(tokenizer_on_disk["combined_sha256"])
        )
        # The tokenizer hash covers tokenizer/config artifacts and the
        # weight hash covers weights - never the same set.
        assert evidence.tokenizer_sha256 != evidence.combined_sha256

    def test_runtime_loads_with_both_hashes_verified(
        self, tiny_artifact: Path
    ) -> None:
        weights = hash_weight_files(tiny_artifact)
        tokenizer = hash_tokenizer_files(tiny_artifact)
        runtime = ModelServingRuntime(
            artifact_dir=tiny_artifact,
            expected_artifact_sha256=str(weights["combined_sha256"]),
            engine=TransformersEngine(context_window_tokens=64),
            served_model_alias="tiny-genuine",
            model_identity="tiny-test-model",
            tokenizer_sha256=str(tokenizer["combined_sha256"]),
        )
        evidence = runtime.load()
        assert evidence.combined_sha256 == str(weights["combined_sha256"])
        identity = runtime.identity()
        assert identity["tokenizer_sha256"] == str(
            tokenizer["combined_sha256"]
        )
        assert identity["tokenizer_sha256_source"] == "engine-tokenizer-evidence"

    def test_configured_tokenizer_mismatch_refuses_load(
        self, tiny_artifact: Path
    ) -> None:
        weights = hash_weight_files(tiny_artifact)
        runtime = ModelServingRuntime(
            artifact_dir=tiny_artifact,
            expected_artifact_sha256=str(weights["combined_sha256"]),
            engine=TransformersEngine(context_window_tokens=64),
            served_model_alias="tiny-genuine",
            model_identity="tiny-test-model",
            tokenizer_sha256="c" * 64,
        )
        with pytest.raises(ServingRuntimeError, match="tokenizer artifact"):
            runtime.load()

    def test_engine_without_tokenizer_evidence_refuses_expectation(
        self, tiny_artifact: Path
    ) -> None:
        from lightworld_ai.serving.engines import ArtifactHashEngine

        weights = hash_weight_files(tiny_artifact)
        runtime = ModelServingRuntime(
            artifact_dir=tiny_artifact,
            expected_artifact_sha256=str(weights["combined_sha256"]),
            engine=ArtifactHashEngine(context_window_tokens=64),
            served_model_alias="reference",
            model_identity="ref-model",
            tokenizer_sha256="d" * 64,
        )
        with pytest.raises(ServingRuntimeError, match="tokenizer artifact"):
            runtime.load()


# ----------------------------------------------------------------------
# Safetensors enforcement + offline-only loading + no remote code.
# ----------------------------------------------------------------------
class TestLoadDiscipline:
    def test_pickle_format_weights_refused(self, tiny_artifact: Path) -> None:
        unsafe = tiny_artifact.parent / "pickle-weights"
        unsafe.mkdir()
        (unsafe / "model.bin").write_bytes(b"pickle-payload" * 8)
        engine = TransformersEngine(context_window_tokens=64)
        with pytest.raises(ServingEngineError, match="safetensors"):
            engine.load(unsafe)

    def test_gguf_weights_refused(self, tiny_artifact: Path) -> None:
        gguf_dir = tiny_artifact.parent / "gguf-weights"
        gguf_dir.mkdir()
        (gguf_dir / "model.gguf").write_bytes(b"gguf-payload" * 8)
        engine = TransformersEngine(context_window_tokens=64)
        with pytest.raises(ServingEngineError, match="refused format"):
            engine.load(gguf_dir)

    def test_missing_any_safetensors_refused(self, tmp_path: Path) -> None:
        empty = tmp_path / "not-a-model"
        empty.mkdir()
        (empty / "notes.txt").write_text("no weights here")
        engine = TransformersEngine(context_window_tokens=64)
        with pytest.raises(ServingEngineError, match="no artifact files"):
            engine.load(empty)

    def test_offline_only_and_remote_code_disabled_on_load(
        self, tiny_artifact: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The from_pretrained calls must carry local_files_only=True and
        trust_remote_code=False (asserted on the real library call)."""
        # transformers 5.x replaces sys.modules["transformers"] with a
        # fresh LazyModule during model construction (e.g. the artifact
        # builder); the collection-time module binding above is then
        # stale. Re-resolve the CANONICAL module object at test time so
        # the spies patch the exact object the engine will import.
        import transformers as transformers_api

        seen: list[dict[str, object]] = []

        real_tokenizer_cls = transformers_api.AutoTokenizer
        real_model_cls = transformers_api.AutoModelForCausalLM

        class _SpyTokenizer:
            @classmethod
            def from_pretrained(cls, *args: object, **kwargs: object) -> object:
                seen.append({"kind": "tokenizer", "kwargs": kwargs})
                return real_tokenizer_cls.from_pretrained(*args, **kwargs)  # type: ignore[arg-type]

        class _SpyModel:
            @classmethod
            def from_pretrained(cls, *args: object, **kwargs: object) -> object:
                seen.append({"kind": "model", "kwargs": kwargs})
                return real_model_cls.from_pretrained(*args, **kwargs)  # type: ignore[arg-type]

        monkeypatch.setattr(
            transformers_api, "AutoTokenizer", _SpyTokenizer
        )
        monkeypatch.setattr(
            transformers_api, "AutoModelForCausalLM", _SpyModel
        )
        engine = TransformersEngine(context_window_tokens=64)
        engine.load(tiny_artifact)
        tokenizer_call = next(s for s in seen if s["kind"] == "tokenizer")
        model_call = next(s for s in seen if s["kind"] == "model")
        for call in (tokenizer_call, model_call):
            kwargs = call["kwargs"]
            assert kwargs.get("local_files_only") is True
            assert kwargs.get("trust_remote_code") is False


# ----------------------------------------------------------------------
# Genuine token streaming + effective cancellation.
# ----------------------------------------------------------------------
class TestGenuineStreamingGeneration:
    async def test_streamed_text_equals_non_streaming_generation(
        self, tiny_artifact: Path
    ) -> None:
        engine = TransformersEngine(context_window_tokens=64)
        engine.load(tiny_artifact)
        prompt = "the answer is"
        # Non-streaming reference (greedy, fixed max tokens).
        inputs = engine._tokenizer(prompt, return_tensors="pt")
        reference = engine._model.generate(
            **inputs, max_new_tokens=12, do_sample=False
        )
        reference_text = engine._tokenizer.decode(
            reference[0][inputs["input_ids"].shape[1]:],
            skip_special_tokens=True,
        )
        # Streamed: chunks arrive as generated; concatenation must equal
        # the reference generation exactly.
        chunks: list[str] = []
        async for chunk in engine.generate_stream(prompt, max_tokens=12):
            chunks.append(chunk)
        assert chunks, "genuine streaming produced no chunks"
        assert "".join(chunks) == reference_text

    async def test_chunks_stream_progressively_not_one_block(
        self, tiny_artifact: Path
    ) -> None:
        engine = TransformersEngine(context_window_tokens=64)
        engine.load(tiny_artifact)
        arrivals: list[float] = []
        start = asyncio.get_running_loop().time()
        count = 0
        async for _chunk in engine.generate_stream(
            "hello world test", max_tokens=24
        ):
            arrivals.append(asyncio.get_running_loop().time() - start)
            count += 1
        # More than one arrival means output was genuinely incremental.
        assert count > 1, "generation arrived as a single blocking block"

    async def test_should_stop_ends_generation_compute(
        self, tiny_artifact: Path
    ) -> None:
        engine = TransformersEngine(context_window_tokens=64)
        engine.load(tiny_artifact)
        produced_chunks: list[str] = []

        stop_flag = {"stop": False}

        def should_stop() -> bool:
            return stop_flag["stop"]

        async for chunk in engine.generate_stream(
            "the answer is", max_tokens=64, should_stop=should_stop
        ):
            produced_chunks.append(chunk)
            if len(produced_chunks) >= 1:
                stop_flag["stop"] = True
        # Cancellation fired after the first chunk with 64 requested:
        # the StoppingCriteria must have stopped the compute far short.
        assert len(produced_chunks) < 8, (
            "cancellation did not stop the generation compute "
            f"({len(produced_chunks)} chunks for max_tokens=64)"
        )

    async def test_runtime_cancel_aborts_generation(
        self, tiny_artifact: Path
    ) -> None:
        weights = hash_weight_files(tiny_artifact)
        runtime = ModelServingRuntime(
            artifact_dir=tiny_artifact,
            expected_artifact_sha256=str(weights["combined_sha256"]),
            engine=TransformersEngine(context_window_tokens=64),
            served_model_alias="tiny-genuine",
            model_identity="tiny-test-model",
        )
        runtime.load()
        received: list[str] = []
        async for token in runtime.generate(
            request_id="cancel-me",
            messages=[{"role": "user", "content": "the answer is"}],
            max_tokens=64,
        ):
            received.append(token)
            if len(received) >= 1:
                assert runtime.cancel("cancel-me") is True
        stats = runtime.stats()
        assert stats["generations_cancelled"] == 1
        assert stats["generations_completed"] == 0
        assert len(received) < 8, "runtime cancellation did not stop compute"


def test_build_engine_constructs_genuine_engine(tiny_artifact: Path) -> None:
    engine = build_engine(
        TRANSFORMERS_ENGINE, context_window_tokens=64, device="cpu"
    )
    assert isinstance(engine, TransformersEngine)
    evidence = engine.load(tiny_artifact)
    assert isinstance(evidence, LoadedArtifactEvidence)
    assert evidence.engine_kind == TRANSFORMERS_ENGINE
