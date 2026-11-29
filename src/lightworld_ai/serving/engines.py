"""Serving engines: the ONLY components allowed to produce model output.

DIRECTIVE 008 Task 1 contract - "actual model loading". An engine must
physically READ every artifact file from disk into memory and return
:class:`LoadedArtifactEvidence` computed from the bytes it actually read.
The runtime refuses to serve anything an engine did not genuinely load:
a model NAME is never treated as proof of loaded weights.

Two engine kinds exist and are never conflated:

* :class:`ArtifactHashEngine` - the deterministic reference engine. It
  genuinely loads and holds the artifact bytes and produces deterministic,
  artifact-grounded continuations derived from a sha256 chain over the
  loaded bytes + the prompt. It proves the SERVING PIPELINE (loading,
  binding, streaming, cancellation, budgets, health) works end-to-end and
  is honestly labelled ``artifact-hash-deterministic`` - it is NOT a neural
  model and never claims intelligence.

* :class:`TransformersEngine` - the genuine open-weight inference engine
  (lazy ``transformers`` import). It loads the weights with the library,
  tokenizes with the artifact tokenizer, and generates with the model. It
  REFUSES to construct when ``transformers`` is unavailable or the weights
  cannot be loaded - never silently substituting anything else.
"""
from __future__ import annotations

import hashlib
import time
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

from lightworld_ai.gateway.weight_verification import (
    WEIGHT_SUFFIXES,
    hash_single_file,
)

ARTIFACT_HASH_ENGINE = "artifact-hash-deterministic"
TRANSFORMERS_ENGINE = "transformers"


@dataclass(frozen=True)
class LoadedArtifactEvidence:
    """What an engine actually loaded - computed from the bytes read."""

    engine_kind: str
    combined_sha256: str
    file_count: int
    total_bytes: int
    files: tuple[dict[str, object], ...] = ()
    loaded_at: float = field(default_factory=time.time)

    def to_dict(self) -> dict[str, object]:
        return {
            "engine_kind": self.engine_kind,
            "combined_sha256": self.combined_sha256,
            "file_count": self.file_count,
            "total_bytes": self.total_bytes,
            "files": [dict(f) for f in self.files],
            "loaded_at": self.loaded_at,
        }


class ServingEngineError(RuntimeError):
    """An engine refused to operate (fail-closed)."""


class ServingEngineProtocol(Protocol):
    """The structural typing contract every serving engine satisfies.

    Engines are the ONLY components allowed to produce model output
    and to load artifact bytes; any object matching this protocol is a
    valid engine (structural typing, no inheritance required).
    """

    kind: str
    token_counter_kind: str

    @property
    def context_window_tokens(self) -> int: ...  # pragma: no cover

    def load(self, artifact_dir: Path) -> LoadedArtifactEvidence: ...  # pragma: no cover

    def token_count(self, text: str) -> int: ...  # pragma: no cover

    def generate_stream(
        self, prompt: str, *, max_tokens: int
    ) -> AsyncIterator[str]: ...  # pragma: no cover

    def unload(self) -> None: ...  # pragma: no cover


def _load_artifact_bytes(
    artifact_dir: Path, *, suffixes: set[str] | None = None
) -> tuple[list[tuple[str, int, bytes]], str]:
    """Physically read every artifact file; return (records, combined hash).

    The combined hash is computed exactly like
    :func:`~lightworld_ai.gateway.weight_verification.hash_weight_files`
    (``path\\0size\\0digest\\n`` records in sorted path order) so an engine's
    loaded-bytes evidence is directly comparable with the independent
    on-disk verification the gateway trusts.
    """
    resolved = artifact_dir.resolve()
    if not resolved.is_dir():
        raise ServingEngineError(f"artifact directory not found: {artifact_dir}")
    records: list[tuple[str, int, bytes]] = []
    for path in sorted(resolved.rglob("*")):
        if path.is_symlink():
            raise ServingEngineError("artifact symlinks are not permitted")
        if not path.is_file():
            continue
        if suffixes is not None and path.suffix.lower() not in suffixes:
            continue
        data = path.read_bytes()
        records.append((str(path.relative_to(resolved)), len(data), data))
    if not records:
        raise ServingEngineError(
            f"no artifact files found under {artifact_dir} (engine loaded nothing)"
        )
    combined = hashlib.sha256()
    for relative_path, size, data in records:
        digest = hashlib.sha256(data).hexdigest()
        combined.update(f"{relative_path}\x00{size}\x00{digest}\n".encode())
    return records, combined.hexdigest()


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
        """Genuinely read every artifact file into memory."""
        records, combined = _load_artifact_bytes(artifact_dir)
        self._records = records
        self._artifact_hash = combined
        evidence = LoadedArtifactEvidence(
            engine_kind=self.kind,
            combined_sha256=combined,
            file_count=len(records),
            total_bytes=sum(size for _p, size, _d in records),
            files=tuple(
                {"path": p, "size_bytes": s, "sha256": hashlib.sha256(d).hexdigest()}
                for p, s, d in records
            ),
        )
        return evidence

    def token_count(self, text: str) -> int:
        """Deterministic approximate token count (never a neural tokenizer)."""
        return max(1, len(text.split()))

    async def generate_stream(
        self, prompt: str, *, max_tokens: int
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
    artifact directory actually contains. Generation is real model
    inference on the loaded weights with the artifact tokenizer.
    """

    kind = TRANSFORMERS_ENGINE
    token_counter_kind = "artifact-tokenizer"  # noqa: S105 - label, not a secret

    def __init__(
        self,
        *,
        device: str = "cpu",
        context_window_tokens: int = 4096,
        dtype: str = "float32",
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
        self._pipeline = None
        self._artifact_hash = ""
        self._loaded_evidence: LoadedArtifactEvidence | None = None

    @property
    def context_window_tokens(self) -> int:
        return self._context_window_tokens

    def load(self, artifact_dir: Path) -> LoadedArtifactEvidence:
        """Load the weights genuinely with transformers and keep evidence."""
        records, combined = _load_artifact_bytes(
            artifact_dir, suffixes=WEIGHT_SUFFIXES | {".json"}
        )
        torch_dtype = {
            "float32": self._torch.float32,
            "float16": self._torch.float16,
            "bfloat16": self._torch.bfloat16,
        }.get(self._dtype, self._torch.float32)
        self._pipeline = self._transformers.pipeline(
            "text-generation",
            model=str(artifact_dir.resolve()),
            torch_dtype=torch_dtype,
            device=self._device,
        )
        self._artifact_hash = combined
        evidence = LoadedArtifactEvidence(
            engine_kind=self.kind,
            combined_sha256=combined,
            file_count=len(records),
            total_bytes=sum(size for _p, size, _d in records),
        )
        self._loaded_evidence = evidence
        return evidence

    def token_count(self, text: str) -> int:
        """Count with the ACTUAL artifact tokenizer."""
        if self._pipeline is None:  # pragma: no cover - defensive
            raise ServingEngineError("engine has not loaded the artifact yet")
        return len(self._pipeline.tokenizer.encode(text))

    async def generate_stream(
        self, prompt: str, *, max_tokens: int
    ) -> AsyncIterator[str]:
        """Stream real model inference, chunk by chunk."""
        if self._pipeline is None:  # pragma: no cover - defensive
            raise ServingEngineError("engine has not loaded the artifact yet")
        from concurrent.futures import ThreadPoolExecutor

        loop_executor = ThreadPoolExecutor(max_workers=1)
        try:
            output = await __import__("asyncio").get_event_loop().run_in_executor(
                loop_executor,
                lambda: self._pipeline(
                    prompt,
                    max_new_tokens=int(max_tokens),
                    do_sample=False,
                    return_full_text=False,
                ),
            )
            text = str(output[0]["generated_text"]) if output else ""
        finally:
            loop_executor.shutdown(wait=False)
        # Emit as word-level chunks to give the streaming contract a pulse.
        position = 0
        while position < len(text):
            step = min(8, len(text) - position)
            yield text[position : position + step]
            position += step

    def unload(self) -> None:
        self._pipeline = None
        self._artifact_hash = ""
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
