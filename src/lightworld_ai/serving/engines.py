"""Serving engines: the ONLY components allowed to produce model output.

DIRECTIVE 008 Task 1 contract - "actual model loading". An engine must
physically READ every artifact file from disk into memory and return
:class:`LoadedArtifactEvidence` computed from the bytes it actually read.
The runtime refuses to serve anything an engine did not genuinely load:
a model NAME is never treated as proof of loaded weights.

DIRECTIVE 008 addendum C - CONSISTENT artifact hashing + genuine
inference discipline:

* EVERY engine computes its loaded-bytes evidence over EXACTLY the same
  weight-suffix file set as the gateway's independent
  :func:`~lightworld_ai.gateway.weight_verification.hash_weight_files`
  (``path\\0size\\0digest\\n`` records, sorted path order, weight files
  only). A STANDARD model snapshot - weights plus tokenizer/config JSON -
  therefore passes the runtime identity comparison; JSON files never
  poison the weight hash.
* The genuine open-weight engine verifies the TOKENIZER ARTIFACTS
  separately (``hash_tokenizer_files``) and reports the tokenizer hash
  as its own evidence leg - tokenizer identity is bound to content, not
  to a revision string, and never mixed into the weight hash.
* Model loading is OFFLINE-ONLY (``local_files_only=True``), remote code
  is DISABLED (``trust_remote_code=False``), and weights must be
  SAFETENSORS - pickle-format weight files (``.bin``/``.pt``/``.pth``/
  ``.ckpt``) are refused outright (deserialization risk), as are gguf
  files the transformers text-generation path cannot load.
* Generation streams GENUINE tokens: the model generates through
  ``TextIteratorStreamer`` and text is yielded AS IT IS DECODED, never
  post-chunked after a blocking call.
* Cancellation is EFFECTIVE: a ``should_stop`` callable is checked by a
  ``StoppingCriteria`` INSIDE the generate loop (compute stops, not just
  output), and the streamer is ended on abort or consumer disconnect.

Two engine kinds exist and are never conflated:

* :class:`ArtifactHashEngine` - the deterministic reference engine. It
  genuinely loads and holds the artifact bytes and produces deterministic,
  artifact-grounded continuations derived from a sha256 chain over the
  loaded bytes + the prompt. It proves the SERVING PIPELINE (loading,
  binding, streaming, cancellation, budgets, health) works end-to-end and
  is honestly labelled ``artifact-hash-deterministic`` - it is NOT a neural
  model and never claims intelligence.

* :class:`TransformersEngine` - the genuine open-weight inference engine
  (lazy ``transformers`` import). It loads the weights with the library
  OFFLINE, tokenizes with the artifact tokenizer, and generates with the
  model. It REFUSES to construct when ``transformers`` is unavailable or
  the weights cannot be loaded - never silently substituting anything else.
"""
from __future__ import annotations

import asyncio
import hashlib
import queue
import time
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

from lightworld_ai.gateway.weight_verification import (
    TOKENIZER_SUFFIXES,
    WEIGHT_SUFFIXES,
    hash_single_file,
)

ARTIFACT_HASH_ENGINE = "artifact-hash-deterministic"
TRANSFORMERS_ENGINE = "transformers"

# Pickle-format weight suffixes refused by the genuine engine (safetensors
# enforcement): deserializing these is a code-execution risk, and the
# gguf format is not loadable by the transformers generation path.
_PICKLE_WEIGHT_SUFFIXES = {".bin", ".pt", ".pth", ".ckpt"}
_UNLOADABLE_SUFFIXES = {".gguf"}


@dataclass(frozen=True)
class LoadedArtifactEvidence:
    """What an engine actually loaded - computed from the bytes read.

    ``combined_sha256`` covers the WEIGHT files only (the exact same
    canonical record set as the gateway's independent verification) so a
    standard snapshot - weights + tokenizer/config JSON - passes the
    identity comparison. ``tokenizer_sha256`` is the SEPARATE tokenizer
    artifact hash (weight files never appear in it and vice versa).
    """

    engine_kind: str
    combined_sha256: str
    file_count: int
    total_bytes: int
    files: tuple[dict[str, object], ...] = ()
    tokenizer_sha256: str = ""
    loaded_at: float = field(default_factory=time.time)

    def to_dict(self) -> dict[str, object]:
        return {
            "engine_kind": self.engine_kind,
            "combined_sha256": self.combined_sha256,
            "file_count": self.file_count,
            "total_bytes": self.total_bytes,
            "files": [dict(f) for f in self.files],
            "tokenizer_sha256": self.tokenizer_sha256,
            "loaded_at": self.loaded_at,
        }


class ServingEngineError(RuntimeError):
    """An engine refused to operate (fail-closed)."""


class ServingEngineProtocol(Protocol):
    """The structural typing contract every serving engine satisfies.

    Engines are the ONLY components allowed to produce model output
    and to load artifact bytes; any object matching this protocol is a
    valid engine (structural typing, no inheritance required).

    ``generate_stream`` receives an optional ``should_stop`` callable so
    cancellation can stop the GENERATION COMPUTE (not merely the
    consumer) - the runtime passes its cancel event through this hook.
    """

    kind: str
    token_counter_kind: str

    @property
    def context_window_tokens(self) -> int: ...  # pragma: no cover

    def load(self, artifact_dir: Path) -> LoadedArtifactEvidence: ...  # pragma: no cover

    def token_count(self, text: str) -> int: ...  # pragma: no cover

    def generate_stream(
        self,
        prompt: str,
        *,
        max_tokens: int,
        should_stop: Callable[[], bool] | None = None,
    ) -> AsyncIterator[str]: ...  # pragma: no cover

    def unload(self) -> None: ...  # pragma: no cover


def _hash_records(
    records: list[tuple[str, int, bytes]]
) -> tuple[list[dict[str, object]], str, int]:
    """Per-file digests + the canonical combined hash (weights-only rule).

    The combined hash is computed exactly like
    :func:`~lightworld_ai.gateway.weight_verification.hash_weight_files`
    (``path\\0size\\0digest\\n`` records in sorted path order) so an
    engine's loaded-bytes evidence is DIRECTLY comparable with the
    independent on-disk verification the gateway trusts.
    """
    combined = hashlib.sha256()
    for relative_path, size, data in records:
        digest = hashlib.sha256(data).hexdigest()
        combined.update(f"{relative_path}\x00{size}\x00{digest}\n".encode())
    files = [
        {"path": p, "size_bytes": s, "sha256": hashlib.sha256(d).hexdigest()}
        for p, s, d in records
    ]
    return files, combined.hexdigest(), sum(s for _p, s, _d in records)


def _load_artifact_bytes(
    artifact_dir: Path,
    *,
    suffixes: set[str] | None = None,
    allow: set[str] | None = None,
    refuse: set[str] | None = None,
) -> tuple[list[tuple[str, int, bytes]], str]:
    """Physically read every artifact file; return (records, combined hash).

    ``suffixes`` defaults to the WEIGHT suffixes - the same set the
    gateway hashes - so every engine's combined hash matches the
    independent verification for a standard snapshot (DIRECTIVE 008
    addendum C: consistent artifact hashing). ``allow``/``refuse``
    enforce engine-specific formats on top (e.g. safetensors-only).
    """
    resolved = artifact_dir.resolve()
    if not resolved.is_dir():
        raise ServingEngineError(f"artifact directory not found: {artifact_dir}")
    allowed = suffixes if suffixes is not None else WEIGHT_SUFFIXES
    records: list[tuple[str, int, bytes]] = []
    for path in sorted(resolved.rglob("*")):
        if path.is_symlink():
            raise ServingEngineError("artifact symlinks are not permitted")
        if not path.is_file():
            continue
        suffix = path.suffix.lower()
        if suffix not in allowed:
            continue
        if refuse is not None and suffix in refuse:
            raise ServingEngineError(
                f"weight file {path.name} uses a refused format "
                f"({suffix}); safetensors enforcement: pickle-format "
                "weights are not loadable (fail-closed)"
            )
        data = path.read_bytes()
        records.append((str(path.relative_to(resolved)), len(data), data))
    if not records:
        raise ServingEngineError(
            f"no artifact files found under {artifact_dir} (engine loaded nothing)"
        )
    if allow is not None and not any(
        Path(p).suffix.lower() in allow for p, _s, _d in records
    ):
        raise ServingEngineError(
            "artifact carries no .safetensors weight file; the genuine "
            "engine refuses to load non-safetensors weights"
        )
    _files, combined, _total = _hash_records(records)
    return records, combined


def _hash_tokenizer_artifacts(artifact_dir: Path) -> str:
    """SEPARATE tokenizer artifact hash (never mixed into the weight hash).

    DIRECTIVE 010: operator metadata written by the provisioning tool
    (``manifest.json``) is EXCLUDED - it is provenance ABOUT the artifact,
    not a tokenizer artifact, and its presence must not change the model's
    tokenizer identity (provisioning records the hash before the manifest
    exists; offline re-verification must match it afterwards).
    """
    resolved = artifact_dir.resolve()
    records: list[tuple[str, int, str]] = []
    for path in sorted(resolved.rglob("*")):
        if path.is_symlink() or not path.is_file():
            continue
        if path.name.lower() == "manifest.json":
            continue
        if path.suffix.lower() not in TOKENIZER_SUFFIXES:
            continue
        digest, size = hash_single_file(path)
        records.append((str(path.relative_to(resolved)), size, digest))
    if not records:
        raise ServingEngineError(
            "no tokenizer artifacts (vocab/merges/config) found under "
            f"{artifact_dir}; separate tokenizer verification is impossible"
        )
    combined = hashlib.sha256()
    for relative_path, size, digest in records:
        combined.update(f"{relative_path}\x00{size}\x00{digest}\n".encode())
    return combined.hexdigest()


class ArtifactHashEngine:
    """Deterministic reference engine bound to the ACTUAL loaded bytes.

    Honest positioning: it loads the genuine artifact bytes into memory
    (proof of loaded weights) and then produces a deterministic completion
    seeded by sha256(artifact-hash + prompt). Every completion carries the
    engine kind so nothing downstream can mistake it for neural output.
    Token accounting is deterministic whitespace-based approximation, and
    the engine says so through ``token_counter_kind``.
    """

    kind = ARTIFACT_HASH_ENGINE
    token_counter_kind = (
        "whitespace-approximation"  # noqa: S105 - descriptive label, not a secret
    )

    def __init__(self, *, context_window_tokens: int = 4096) -> None:
        self._context_window_tokens = max(1, int(context_window_tokens))
        self._records: list[tuple[str, int, bytes]] = []
        self._artifact_hash = ""

    @property
    def context_window_tokens(self) -> int:
        return self._context_window_tokens

    def load(self, artifact_dir: Path) -> LoadedArtifactEvidence:
        """Genuinely read every artifact file into memory.

        The combined hash covers the WEIGHT files only - the exact set
        the gateway verifies - so the evidence agrees with independent
        verification for any standard snapshot.
        """
        records, combined = _load_artifact_bytes(artifact_dir)
        self._records = records
        self._artifact_hash = combined
        files, _hash, total = _hash_records(records)
        evidence = LoadedArtifactEvidence(
            engine_kind=self.kind,
            combined_sha256=combined,
            file_count=len(records),
            total_bytes=total,
            files=tuple(files),
        )
        return evidence

    def token_count(self, text: str) -> int:
        """Deterministic approximate token count (never a neural tokenizer)."""
        return max(1, len(text.split()))

    async def generate_stream(
        self,
        prompt: str,
        *,
        max_tokens: int,
        should_stop: Callable[[], bool] | None = None,
    ) -> AsyncIterator[str]:
        """Yield deterministic artifact-grounded token strings."""
        if not self._records:  # pragma: no cover - defensive fail-closed
            raise ServingEngineError("engine has not loaded any artifact bytes")
        seed_source = hashlib.sha256(
            f"{self._artifact_hash}\x00{prompt}".encode()
        ).hexdigest()
        # Deterministic reference continuation: 6-word chunks drawn from the
        # seed. Stable across restarts for identical artifact + prompt.
        words = [
            "serving",
            seed_source[:8],
            "bound",
            "artifact",
            seed_source[8:16],
            "deterministically",
            "loaded",
            seed_source[16:24],
            "bytes",
        ]
        emitted = 0
        while emitted < max_tokens:
            if should_stop is not None and should_stop():
                return
            chunk = " ".join(words[(emitted + offset) % len(words)] for offset in range(6))
            yield chunk + " "
            emitted += 6

    def unload(self) -> None:
        """Drop the loaded bytes."""
        self._records = []
        self._artifact_hash = ""


class TransformersEngine:
    """Genuine open-weight inference engine (lazy transformers import).

    Constructed ONLY when the ``transformers`` package imports successfully
    (construction fails closed otherwise) and only loads the weights the
    artifact directory actually contains, under the addendum C discipline:
    OFFLINE-ONLY loading (no hub fallback), remote code DISABLED, weights
    SAFETENSORS-ONLY (pickle-format weight files refused), artifact hashing
    CONSISTENT with the gateway (weights-only combined hash) plus a
    SEPARATE tokenizer artifact verification, GENUINE token streaming via
    ``TextIteratorStreamer``, and EFFECTIVE cancellation through a
    ``StoppingCriteria`` that consults the runtime's stop hook inside the
    generate loop.
    """

    kind = TRANSFORMERS_ENGINE
    token_counter_kind = "artifact-tokenizer"  # noqa: S105 - label, not a secret

    def __init__(
        self,
        *,
        device: str = "cpu",
        context_window_tokens: int = 4096,
        dtype: str = "float32",
        stream_timeout_seconds: float = 120.0,
    ) -> None:
        try:
            import torch
            import transformers
        except ImportError as exc:  # pragma: no cover - environment-dependent
            raise ServingEngineError(
                "transformers/torch are not installed; the genuine open-weight "
                "engine refuses to construct (no silent substitution)"
            ) from exc
        self._transformers = transformers
        self._torch = torch
        self._device = device
        self._dtype = dtype
        self._context_window_tokens = max(1, int(context_window_tokens))
        # DIRECTIVE 010: bounded streamer waits. A generation that dies
        # BEFORE its first token (e.g. a prompt longer than the model's
        # positional capacity) must surface as an honest error, never an
        # unbounded hang: the streamer wait is capped and the worker's
        # exception is always drained.
        self._stream_timeout_seconds = max(1.0, float(stream_timeout_seconds))
        self._model: object | None = None
        self._tokenizer: object | None = None
        self._artifact_hash = ""
        self._tokenizer_hash = ""
        self._loaded_evidence: LoadedArtifactEvidence | None = None
        self._max_positions: int | None = None

    @property
    def context_window_tokens(self) -> int:
        return self._context_window_tokens

    # ------------------------------------------------------------------
    # Loading: offline-only, safetensors-only, consistent hashing,
    # separate tokenizer verification.
    # ------------------------------------------------------------------
    def load(self, artifact_dir: Path) -> LoadedArtifactEvidence:
        """Load the weights genuinely with transformers (offline-only)."""
        resolved = artifact_dir.resolve()
        records, combined = _load_artifact_bytes(
            artifact_dir,
            suffixes=WEIGHT_SUFFIXES,
            allow={".safetensors"},
            refuse=_PICKLE_WEIGHT_SUFFIXES | _UNLOADABLE_SUFFIXES,
        )
        # SEPARATE tokenizer verification (tokenizer/config artifacts, never
        # mixed into the weight hash).
        tokenizer_hash = _hash_tokenizer_artifacts(artifact_dir)

        torch_dtype = {
            "float32": self._torch.float32,
            "float16": self._torch.float16,
            "bfloat16": self._torch.bfloat16,
        }.get(self._dtype, self._torch.float32)
        # OFFLINE-ONLY: a missing local file must be an error, never a hub
        # fetch. Remote code execution is disabled.
        tokenizer = self._transformers.AutoTokenizer.from_pretrained(
            str(resolved),
            local_files_only=True,
            trust_remote_code=False,
        )
        model = self._transformers.AutoModelForCausalLM.from_pretrained(
            str(resolved),
            local_files_only=True,
            trust_remote_code=False,
            torch_dtype=torch_dtype,
        )
        # transformers 5.x types ``.to()`` through a descriptor wrapper
        # mypy cannot reconcile with a device string; the runtime call is
        # unchanged (Model.to accepts device strings by contract).
        model_api: Any = model
        model_api.to(self._device)
        model_api.eval()
        # DIRECTIVE 010: record the model's TRUE positional capacity so a
        # prompt the model CANNOT process is refused honestly and fast (the
        # configured context window is an operator policy; the model's
        # positional table is a hard architectural fact).
        model_config = getattr(model, "config", None)
        positions = getattr(model_config, "n_positions", None) or getattr(
            model_config, "max_position_embeddings", None
        )
        self._max_positions = int(positions) if positions else None
        self._tokenizer = tokenizer
        self._model = model
        self._artifact_hash = combined
        self._tokenizer_hash = tokenizer_hash
        files, _hash, total = _hash_records(records)
        evidence = LoadedArtifactEvidence(
            engine_kind=self.kind,
            combined_sha256=combined,
            file_count=len(records),
            total_bytes=total,
            files=tuple(files),
            tokenizer_sha256=tokenizer_hash,
        )
        self._loaded_evidence = evidence
        return evidence

    def token_count(self, text: str) -> int:
        """Count with the ACTUAL artifact tokenizer."""
        if self._tokenizer is None:  # pragma: no cover - defensive
            raise ServingEngineError("engine has not loaded the artifact yet")
        return len(self._tokenizer.encode(text))  # type: ignore[attr-defined]

    # ------------------------------------------------------------------
    # Genuine streaming generation with effective cancellation.
    # ------------------------------------------------------------------
    async def generate_stream(
        self,
        prompt: str,
        *,
        max_tokens: int,
        should_stop: Callable[[], bool] | None = None,
    ) -> AsyncIterator[str]:
        """Stream REAL model inference, token by token, as it is decoded.

        The generation runs in a dedicated worker thread with a
        ``TextIteratorStreamer``; every yielded chunk is text the model
        JUST produced (never a post-chunked blocking result). Cancellation
        is effective: the ``should_stop`` hook is consulted by a
        ``StoppingCriteria`` inside the generate loop, so the compute
        itself stops - and the streamer is ended on abort or on consumer
        disconnect so no work is leaked.
        """
        if self._model is None or self._tokenizer is None:
            raise ServingEngineError("engine has not loaded the artifact yet")
        from concurrent.futures import ThreadPoolExecutor

        # Opaque library surfaces (lazy imports - no stubs, Any at the
        # type layer by construction at runtime).
        transformers_api: Any = self._transformers
        engine_model: Any = self._model

        # DIRECTIVE 010: honest fast refusal for prompts the MODEL cannot
        # process. The operator's context window policy may allow a prompt
        # that exceeds the model's actual positional table; generating then
        # crashes in the worker BEFORE the first token - which used to hang
        # the stream forever. Measure with the REAL tokenizer and refuse.
        if self._max_positions is not None:
            prompt_token_count = len(self._tokenizer.encode(prompt))  # type: ignore[attr-defined]
            if prompt_token_count > self._max_positions:
                raise ServingEngineError(
                    f"prompt is ~{prompt_token_count} tokens but the loaded "
                    f"model's positional capacity is {self._max_positions}; "
                    "refusing instead of hanging on a generation that cannot start"
                )

        class _CancelCriteria(
            transformers_api.StoppingCriteria
        ):
            """Stop the generate loop when the runtime cancels."""

            stopped_by_cancel = False

            def __call__(
                self, input_ids: object, scores: object, **kwargs: object
            ) -> bool:
                if should_stop is not None and should_stop():
                    self.stopped_by_cancel = True
                    return True
                return False

        cancel_criteria = _CancelCriteria()
        stopping = transformers_api.StoppingCriteriaList([cancel_criteria])
        # DIRECTIVE 010: BOUNDED streamer waits. timeout makes the streamer's
        # queue.get raise queue.Empty instead of blocking forever, so a
        # worker that dies before its first token can never wedge the stream.
        streamer = transformers_api.TextIteratorStreamer(
            self._tokenizer, skip_prompt=True, timeout=self._stream_timeout_seconds
        )
        tokenizer: Any = self._tokenizer
        tokenized = tokenizer(prompt, return_tensors="pt")
        input_ids = tokenized["input_ids"].to(self._device)
        attention_mask = tokenized.get("attention_mask")
        gen_kwargs: dict[str, object] = {
            "input_ids": input_ids,
            "max_new_tokens": int(max_tokens),
            "do_sample": False,
            "streamer": streamer,
            "stopping_criteria": stopping,
        }
        if attention_mask is not None:
            gen_kwargs["attention_mask"] = attention_mask.to(self._device)

        exhausted: object = object()  # per-call stream-exhaustion sentinel
        executor = ThreadPoolExecutor(max_workers=1)
        try:
            future = executor.submit(
                lambda: engine_model.generate(**gen_kwargs)  # type: ignore[attr-defined]
            )
            loop = asyncio.get_running_loop()
            iterator = iter(streamer)
            stream_deadline = time.monotonic() + self._stream_timeout_seconds
            try:
                while True:
                    if should_stop is not None and should_stop():
                        break
                    try:
                        chunk = await loop.run_in_executor(
                            None, lambda: next(iterator, exhausted)
                        )
                    except queue.Empty:
                        # No token within the bounded wait. If the caller's
                        # stop hook fired, end; otherwise keep waiting up to
                        # the stream deadline - a slow first token is not an
                        # error, an UNBOUNDED wait is.
                        if should_stop is not None and should_stop():
                            break
                        if time.monotonic() > stream_deadline:
                            break
                        continue
                    if chunk is exhausted:
                        break
                    if chunk:
                        yield str(chunk)
            finally:
                # Unblock any waiting consumer; when the StoppingCriteria
                # has fired (or generation simply finished) the worker
                # completes promptly. On consumer disconnect the runtime
                # sets its cancel event, which the criteria consults.
                streamer.end()
                # Surface generation errors (fail-closed). A worker that
                # crashed before its first token raises here - honestly,
                # instead of leaving the stream wedged.
                try:
                    await loop.run_in_executor(None, future.result)
                except Exception as exc:
                    raise ServingEngineError(
                        f"generation failed inside the model worker: {exc}"
                    ) from exc
        finally:
            executor.shutdown(wait=False)

    def unload(self) -> None:
        self._model = None
        self._tokenizer = None
        self._artifact_hash = ""
        self._tokenizer_hash = ""
        self._loaded_evidence = None


def build_engine(engine_kind: str, **kwargs: object) -> ServingEngineProtocol:
    """Construct an engine by explicit kind (fail-closed on unknown kinds)."""
    if engine_kind == ARTIFACT_HASH_ENGINE:
        return ArtifactHashEngine(
            context_window_tokens=int(str(kwargs.get("context_window_tokens", 4096)))
        )
    if engine_kind == TRANSFORMERS_ENGINE:
        return TransformersEngine(
            device=str(kwargs.get("device", "cpu")),
            context_window_tokens=int(str(kwargs.get("context_window_tokens", 4096))),
            dtype=str(kwargs.get("dtype", "float32")),
        )
    raise ServingEngineError(f"unknown engine kind: {engine_kind!r}")


__all__ = [
    "ARTIFACT_HASH_ENGINE",
    "TRANSFORMERS_ENGINE",
    "ArtifactHashEngine",
    "LoadedArtifactEvidence",
    "ServingEngineError",
    "TransformersEngine",
    "build_engine",
    "hash_single_file",
]
