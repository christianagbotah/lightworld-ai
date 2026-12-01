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

DIRECTIVE 011 operational runtime corrections (this session):

* STREAMING artifact hashing: the genuine engine computes its
  loaded-bytes evidence by STREAMING every weight file through 1 MiB
  reads (every byte is physically read and hashed, exactly as the
  gateway's independent verification does) WITHOUT retaining any
  whole-file buffer - serving memory no longer scales with the artifact
  size (the uncorrected engine held the entire safetensors file in RAM
  while ALSO loading the model, which OOM-killed a 4 GiB host on the
  Qwen3-0.6B journey). The deterministic reference engine still
  retains the bytes on purpose (its generations are seeded from them)
  and is honestly labelled through ``artifact_read_mode``.
* CORRECT dtype loading: the model loads through the canonical
  transformers 5.x ``dtype`` argument (the legacy ``torch_dtype`` kwarg
  is deprecated and warned against), with ``low_cpu_mem_usage=True``;
  ``dtype="auto"`` loads the checkpoint's NATIVE precision (e.g. BF16
  Qwen3 weights stay BF16) instead of silently upcasting to FP32.
* MODEL-NATIVE chat-template rendering: a chat-tuned model is prompted
  through its own tokenizer chat template (``add_generation_prompt=True``)
  rather than raw text; a base model without a template falls back to
  the raw prompt unchanged (never fabricated).
* SPECIAL-TOKEN REMOVAL: the streamer decodes with
  ``skip_special_tokens=True`` so template/control tokens (e.g.
  ``<|im_end|>``) never leak into served output.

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
from typing import Any, Protocol, cast

from lightworld_ai.gateway.weight_verification import (
    TOKENIZER_SUFFIXES,
    WEIGHT_SUFFIXES,
    hash_single_file,
)

ARTIFACT_HASH_ENGINE = "artifact-hash-deterministic"
TRANSFORMERS_ENGINE = "transformers"
LLAMACPP_ENGINE = "llamacpp"

# How an engine physically read the artifact bytes (honesty label in the
# loaded-bytes evidence; the hash is identical either way).
READ_MODE_WHOLE_FILE = "whole-file-retained"
READ_MODE_STREAMING = "streaming-chunked"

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
    artifact_read_mode: str = READ_MODE_WHOLE_FILE

    def to_dict(self) -> dict[str, object]:
        return {
            "engine_kind": self.engine_kind,
            "combined_sha256": self.combined_sha256,
            "file_count": self.file_count,
            "total_bytes": self.total_bytes,
            "files": [dict(f) for f in self.files],
            "tokenizer_sha256": self.tokenizer_sha256,
            "loaded_at": self.loaded_at,
            "artifact_read_mode": self.artifact_read_mode,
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


def _stream_hash_artifact(
    artifact_dir: Path,
    *,
    suffixes: set[str] | None = None,
    allow: set[str] | None = None,
    refuse: set[str] | None = None,
) -> tuple[list[dict[str, object]], str, int]:
    """Hash every artifact file by STREAMING reads (no whole-file buffers).

    DIRECTIVE 011 correction: the loaded-bytes evidence is computed over
    EXACTLY the same canonical record set (``path\0size\0digest\n`` in
    sorted path order, weight files only) but each file is read chunk by
    chunk through :func:`hash_single_file` (1 MiB blocks) - every byte is
    still physically read from disk, yet no whole-file buffer is ever
    retained. Peak hashing memory is bounded by the chunk size instead
    of the artifact size, so a multi-GiB artifact can be evidenced on a
    small host while the model itself is being loaded.
    """
    resolved = artifact_dir.resolve()
    if not resolved.is_dir():
        raise ServingEngineError(f"artifact directory not found: {artifact_dir}")
    allowed = suffixes if suffixes is not None else WEIGHT_SUFFIXES
    records: list[tuple[str, int, str]] = []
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
        digest, size = hash_single_file(path)
        records.append((str(path.relative_to(resolved)), size, digest))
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
    files = [{"path": p, "size_bytes": s, "sha256": d} for p, s, d in records]
    combined = hashlib.sha256()
    for relative_path, size, digest in records:
        combined.update(f"{relative_path}\x00{size}\x00{digest}\n".encode())
    total = sum(size for _p, size, _d in records)
    return files, combined.hexdigest(), total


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
            artifact_read_mode=READ_MODE_WHOLE_FILE,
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
    SAFETENSORS-ONLY (pickle-format weight files refused), STREAMING
    artifact hashing consistent with the gateway (weights-only combined
    hash, no whole-file buffers retained) plus a SEPARATE tokenizer
    artifact verification, CORRECT dtype loading through the canonical
    transformers 5.x ``dtype`` argument (native precision by default),
    MODEL-NATIVE chat-template prompt rendering, SPECIAL-TOKEN-FREE
    streamed output, GENUINE token streaming via ``TextIteratorStreamer``,
    and EFFECTIVE cancellation through a ``StoppingCriteria`` that consults
    the runtime's stop hook inside the generate loop.
    """

    kind = TRANSFORMERS_ENGINE
    token_counter_kind = "artifact-tokenizer"  # noqa: S105 - label, not a secret

    def __init__(
        self,
        *,
        device: str = "cpu",
        context_window_tokens: int = 4096,
        dtype: str = "auto",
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
        if dtype not in {"auto", "float32", "float16", "bfloat16"}:
            raise ServingEngineError(
                f"unknown dtype {dtype!r}; expected auto/float32/float16/bfloat16"
            )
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
        self._loaded_dtype: str = ""
        self._last_template_mode: str = ""

    @property
    def context_window_tokens(self) -> int:
        return self._context_window_tokens

    # ------------------------------------------------------------------
    # Loading: offline-only, safetensors-only, consistent hashing,
    # separate tokenizer verification.
    # ------------------------------------------------------------------
    def load(self, artifact_dir: Path) -> LoadedArtifactEvidence:
        """Load the weights genuinely with transformers (offline-only).

        DIRECTIVE 011 corrections on this path: the loaded-bytes evidence is
        computed by STREAMING hash reads (no whole-file buffer retained -
        peak hashing memory is the 1 MiB chunk, not the artifact size), and
        the model loads through the CANONICAL ``dtype`` argument with
        ``low_cpu_mem_usage=True``; ``dtype="auto"`` keeps the checkpoint's
        native precision instead of silently upcasting to FP32.
        """
        resolved = artifact_dir.resolve()
        files, combined, total = _stream_hash_artifact(
            artifact_dir,
            suffixes=WEIGHT_SUFFIXES,
            allow={".safetensors"},
            refuse=_PICKLE_WEIGHT_SUFFIXES | _UNLOADABLE_SUFFIXES,
        )
        # SEPARATE tokenizer verification (tokenizer/config artifacts, never
        # mixed into the weight hash).
        tokenizer_hash = _hash_tokenizer_artifacts(artifact_dir)

        # CORRECT dtype loading (DIRECTIVE 011): the canonical transformers
        # 5.x argument is ``dtype`` (the legacy ``torch_dtype`` kwarg is
        # deprecated and warned). "auto" preserves the checkpoint's native
        # precision (e.g. BF16 Qwen3 weights stay BF16); explicit values
        # upcast/downcast on operator instruction, never silently.
        dtype_map = {
            "float32": self._torch.float32,
            "float16": self._torch.float16,
            "bfloat16": self._torch.bfloat16,
        }
        load_dtype: object = (
            dtype_map[self._dtype] if self._dtype != "auto" else "auto"
        )
        # OFFLINE-ONLY: a missing local file must be an error, never a hub
        # fetch. Remote code execution is disabled. low_cpu_mem_usage keeps
        # the load peak to the mapped weights instead of a full dense copy.
        model_load_kwargs: dict[str, object] = {
            "local_files_only": True,
            "trust_remote_code": False,
            "dtype": load_dtype,
            "low_cpu_mem_usage": True,
        }
        tokenizer = self._transformers.AutoTokenizer.from_pretrained(
            str(resolved),
            local_files_only=True,
            trust_remote_code=False,
        )
        model = self._transformers.AutoModelForCausalLM.from_pretrained(
            str(resolved),
            **model_load_kwargs,
        )
        # transformers 5.x types ``.to()`` through a descriptor wrapper
        # mypy cannot reconcile with a device string; the runtime call is
        # unchanged (Model.to accepts device strings by contract).
        model_api: Any = model
        model_api.to(self._device)
        model_api.eval()
        # Record the LOADED dtype honestly (evidence, not a claim): "auto"
        # resolves to the checkpoint's native precision.
        loaded_dtype = str(getattr(getattr(model, "config", None), "dtype", "")) or (
            "auto-native" if self._dtype == "auto" else self._dtype
        )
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
        evidence = LoadedArtifactEvidence(
            engine_kind=self.kind,
            combined_sha256=combined,
            file_count=len(files),
            total_bytes=total,
            files=tuple(files),
            tokenizer_sha256=tokenizer_hash,
            artifact_read_mode=READ_MODE_STREAMING,
        )
        self._loaded_evidence = evidence
        self._loaded_dtype = loaded_dtype
        return evidence

    def token_count(self, text: str) -> int:
        """Count with the ACTUAL artifact tokenizer."""
        if self._tokenizer is None:  # pragma: no cover - defensive
            raise ServingEngineError("engine has not loaded the artifact yet")
        return len(self._tokenizer.encode(text))  # type: ignore[attr-defined]

    @property
    def loaded_dtype(self) -> str:
        """The precision the model was actually loaded in (evidence label)."""
        return self._loaded_dtype

    @property
    def last_template_mode(self) -> str:
        """The prompt-rendering mode of the most recent generation."""
        return self._last_template_mode

    def _render_prompt(self, prompt: str) -> tuple[str, str]:
        """Render the prompt through the model's NATIVE chat template.

        DIRECTIVE 011 correction: a chat-tuned model is prompted with its
        OWN tokenizer chat template (``add_generation_prompt=True``) rather
        than raw text; a tokenizer with NO chat template falls back to the
        raw prompt unchanged (honestly recorded - nothing is fabricated).
        Qwen3-style thinking mode is disabled for the operational answer
        stream (direct streamed answers, matching the non-thinking policy
        of the frozen baselines); a template that does not understand the
        kwarg falls back to the plain template call.

        Returns ``(rendered_prompt, template_mode)`` where template_mode is
        "model-native-chat-template" or "raw-prompt-no-template".
        """
        tokenizer: Any = self._tokenizer
        template = getattr(tokenizer, "chat_template", None)
        if not template:
            return prompt, "raw-prompt-no-template"
        messages = [{"role": "user", "content": prompt}]
        try:
            rendered = tokenizer.apply_chat_template(
                messages,
                tokenize=False,
                add_generation_prompt=True,
                enable_thinking=False,
            )
        except TypeError:
            # The tokenizer's template does not accept the thinking kwarg
            # (non-Qwen templates); render with the plain native call.
            rendered = tokenizer.apply_chat_template(
                messages, tokenize=False, add_generation_prompt=True
            )
        return str(rendered), "model-native-chat-template"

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

        # DIRECTIVE 011: MODEL-NATIVE chat-template rendering. The prompt is
        # rendered through the tokenizer's own chat template before any
        # token is generated (recorded per-turn in the template mode).
        rendered_prompt, template_mode = self._render_prompt(prompt)
        self._last_template_mode = template_mode

        # DIRECTIVE 010: honest fast refusal for prompts the MODEL cannot
        # process. The operator's context window policy may allow a prompt
        # that exceeds the model's actual positional table; generating then
        # crashes in the worker BEFORE the first token - which used to hang
        # the stream forever. Measure the RENDERED prompt with the REAL
        # tokenizer (the template adds its own control tokens) and refuse.
        if self._max_positions is not None:
            prompt_token_count = len(self._tokenizer.encode(rendered_prompt))  # type: ignore[attr-defined]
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
        # DIRECTIVE 011: SPECIAL-TOKEN REMOVAL - the streamer decodes with
        # skip_special_tokens=True so template/control tokens (e.g.
        # <|im_end|>) never leak into served output.
        streamer = transformers_api.TextIteratorStreamer(
            self._tokenizer,
            skip_prompt=True,
            timeout=self._stream_timeout_seconds,
            skip_special_tokens=True,
        )
        tokenizer: Any = self._tokenizer
        tokenized = tokenizer(rendered_prompt, return_tensors="pt")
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
        self._loaded_dtype = ""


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
            dtype=str(kwargs.get("dtype", "auto")),
        )
    if engine_kind == LLAMACPP_ENGINE:
        # Lazy import: the engine module is only needed for llama.cpp
        # serving (no import cost or failure surface for other kinds).
        from lightworld_ai.serving.llamacpp import LlamaCppEngine

        raw_server_bin = kwargs.get("server_bin")
        server_bin = (
            Path(str(raw_server_bin)) if raw_server_bin is not None else None
        )
        extra_args_raw = kwargs.get("extra_server_args", ()) or ()
        return LlamaCppEngine(
            server_bin=server_bin,
            host=str(kwargs.get("host", "127.0.0.1")),
            port=int(str(kwargs.get("port", 8022))),
            threads=int(str(kwargs.get("threads", 2))),
            context_window_tokens=int(
                str(kwargs.get("context_window_tokens", 4096))
            ),
            api_key=str(kwargs.get("api_key", "")),
            extra_server_args=tuple(
                str(arg) for arg in cast("tuple[object, ...]", extra_args_raw)
            ),
            disable_thinking=bool(kwargs.get("disable_thinking", True)),
            temperature=float(str(kwargs.get("temperature", 0.0))),
            startup_timeout_seconds=float(
                str(kwargs.get("startup_timeout_seconds", 900.0))
            ),
            request_timeout_seconds=float(
                str(kwargs.get("request_timeout_seconds", 300.0))
            ),
            base_url=str(kwargs.get("base_url", "") or ""),
        )
    raise ServingEngineError(f"unknown engine kind: {engine_kind!r}")


__all__ = [
    "ARTIFACT_HASH_ENGINE",
    "LLAMACPP_ENGINE",
    "READ_MODE_STREAMING",
    "READ_MODE_WHOLE_FILE",
    "TRANSFORMERS_ENGINE",
    "ArtifactHashEngine",
    "LoadedArtifactEvidence",
    "ServingEngineError",
    "TransformersEngine",
    "build_engine",
    "hash_single_file",
]
