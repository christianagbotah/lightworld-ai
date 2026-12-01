"""The isolated model-serving runtime (DIRECTIVE 008 Task 1).

One :class:`ModelServingRuntime` binds ONE artifact directory to ONE
engine process and enforces, in one place:

* **Immutable artifact binding** - the artifact hash is re-computed from
  disk BEFORE load and must match the expected manifest value exactly; a
  load-time file-stat snapshot (path/size/mtime_ns) is kept and re-checked
  for tampering on every readiness probe. A runtime whose artifact changed
  under it REFUSES traffic rather than serving drifted weights.
* **Resource controls** - artifact size ceiling, bounded concurrent
  generations, per-request token budget, and wall-clock generation budget.
  Non-finite or non-positive limits are refused at construction.
* **Cancellation** - every generation is tracked with its own cancel
  event; ``cancel()`` (endpoint or client disconnect) aborts mid-stream.
* **Context management** - conversation history is truncated to the
  engine's context window; a single oversized message is refused instead
  of being silently truncated.
* **Health monitoring** - liveness/readiness split: `/health` says the
  process is up; `/ready` says an artifact is loaded, verified, untampered
  and capacity is available. Counters track started/completed/cancelled/
  failed generations and the last error.

The runtime is deliberately ISOLATED: it holds no database session, no
application settings and no credentials beyond its optional serving key.
It is designed to run in its own process (``scripts/serve_local_model.py``)
so model-serving workloads never share the API process.
"""
from __future__ import annotations

import asyncio
import math
import os
import time
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from pathlib import Path

from lightworld_ai.gateway.weight_verification import (
    ArtifactVerificationError,
    hash_weight_files,
)
from lightworld_ai.serving.engines import (
    ARTIFACT_HASH_ENGINE,
    LoadedArtifactEvidence,
    ServingEngineError,
    ServingEngineProtocol,
)


class ServingRuntimeError(RuntimeError):
    """The serving runtime refused to operate (fail-closed)."""


@dataclass
class GenerationLimits:
    """Resource controls. All values must be finite and positive."""

    max_concurrent_generations: int = 2
    max_tokens_per_generation: int = 256
    generation_timeout_seconds: float = 60.0
    max_artifact_bytes: int = 2 * 1024 * 1024 * 1024  # 2 GiB ceiling

    def validate(self) -> None:
        for name, value in (
            ("max_concurrent_generations", self.max_concurrent_generations),
            ("max_tokens_per_generation", self.max_tokens_per_generation),
        ):
            if not isinstance(value, int) or isinstance(value, bool) or value < 1:
                raise ServingRuntimeError(
                    f"{name} must be a positive integer (got {value!r})"
                )
        numeric_limits: list[tuple[str, float]] = [
            ("generation_timeout_seconds", float(self.generation_timeout_seconds)),
            ("max_artifact_bytes", float(self.max_artifact_bytes)),
        ]
        for limit_name, limit_value in numeric_limits:
            if not isinstance(limit_value, (int, float)) or isinstance(limit_value, bool):
                raise ServingRuntimeError(
                    f"{limit_name} must be numeric (got {limit_value!r})"
                )
            if not math.isfinite(float(limit_value)) or float(limit_value) <= 0:
                raise ServingRuntimeError(
                    f"{limit_name} must be finite and positive (got {limit_value!r})"
                )


@dataclass
class GenerationRecord:
    request_id: str
    started_at: float
    cancel_event: asyncio.Event = field(default_factory=asyncio.Event)
    # Outcome marker so each generation is counted EXACTLY once
    # (completed / cancelled / failed - a client disconnect counts as
    # cancelled per the cancellation contract).
    outcome: str = ""


@dataclass
class _StatSnapshot:
    path: str
    size: int
    mtime_ns: int


class ModelServingRuntime:
    """Isolated runtime genuinely serving ONE bound artifact."""

    def __init__(
        self,
        *,
        artifact_dir: Path | str,
        expected_artifact_sha256: str,
        engine: ServingEngineProtocol,
        served_model_alias: str,
        model_identity: str,
        model_version: str = "v1",
        tokenizer_revision: str = "not-applicable",
        tokenizer_sha256: str = "",
        runtime_config_sha256: str = "",
        api_key: str = "",
        limits: GenerationLimits | None = None,
    ) -> None:
        self._artifact_dir = Path(artifact_dir)
        self._expected_sha256 = expected_artifact_sha256.lower()
        if len(self._expected_sha256) != 64 or not all(
            ch in "0123456789abcdef" for ch in self._expected_sha256
        ):
            raise ServingRuntimeError(
                "expected_artifact_sha256 must be a 64-char hex digest"
            )
        self._engine = engine
        self._served_alias = served_model_alias
        self._identity = model_identity
        self._version = model_version
        self._tokenizer_revision = tokenizer_revision
        self._tokenizer_sha256 = tokenizer_sha256.lower()
        self._runtime_config_sha256 = runtime_config_sha256.lower()
        self._api_key = api_key
        self._limits = limits or GenerationLimits()
        self._limits.validate()
        self._semaphore = asyncio.Semaphore(self._limits.max_concurrent_generations)
        self._evidence: LoadedArtifactEvidence | None = None
        self._file_snapshot: list[_StatSnapshot] = []
        self._loaded_at: float | None = None
        self._immutable_binding_intact = True
        self._immutable_failure_reason = ""
        # Health monitoring counters.
        self._generations_started = 0
        self._generations_completed = 0
        self._generations_cancelled = 0
        self._generations_failed = 0
        self._active: dict[str, GenerationRecord] = {}
        self._last_error = ""
        self._started_at = time.time()

    # ------------------------------------------------------------------
    # Load-time verification and immutable binding
    # ------------------------------------------------------------------
    def load(self) -> LoadedArtifactEvidence:
        """Verify the artifact on disk, then genuinely load it.

        Order matters: the on-disk hash must MATCH the expected manifest
        value before the engine reads a single byte of it. Then the engine
        loads and returns its own evidence computed from the bytes read;
        the two must agree or the runtime refuses to come up.
        """
        if self._evidence is not None:
            raise ServingRuntimeError("runtime is already loaded")
        on_disk = hash_weight_files(self._artifact_dir)
        computed = str(on_disk["combined_sha256"])
        if computed != self._expected_sha256:
            raise ServingRuntimeError(
                "artifact verification FAILED before load: computed "
                f"{computed} != expected {self._expected_sha256}; refusing "
                "to serve unverified weights (model-name checks are never "
                "proof of loaded weights)"
            )
        total_bytes = int(str(on_disk["total_bytes"]))
        if total_bytes > self._limits.max_artifact_bytes:
            raise ServingRuntimeError(
                "artifact exceeds the resource ceiling: "
                f"{total_bytes} > {self._limits.max_artifact_bytes} bytes"
            )
        # Load-time immutable snapshot for tamper detection.
        resolved = self._artifact_dir.resolve()
        self._file_snapshot = sorted(
            (
                _StatSnapshot(
                    path=str(path.relative_to(resolved)),
                    size=path.stat().st_size,
                    mtime_ns=path.stat().st_mtime_ns,
                )
                for path in resolved.rglob("*")
                if path.is_file() and not path.is_symlink()
            ),
            key=lambda s: s.path,
        )
        evidence = self._engine.load(self._artifact_dir)
        if evidence.combined_sha256 != computed:
            raise ServingRuntimeError(
                "engine loaded-bytes hash disagrees with the on-disk "
                "verification; refusing to serve (inconsistent evidence)"
            )
        # SEPARATE tokenizer verification (DIRECTIVE 008 addendum C):
        # when a tokenizer artifact hash is configured it must match the
        # engine's tokenizer evidence exactly. A configured expectation
        # that an engine cannot evidence (e.g. the deterministic reference
        # engine, which loads no tokenizer) refuses startup - tokenizer
        # identity is bound to content, never to a revision string.
        engine_tokenizer_sha = str(
            getattr(evidence, "tokenizer_sha256", "") or ""
        ).lower()
        if self._tokenizer_sha256:
            if engine_tokenizer_sha != self._tokenizer_sha256:
                raise ServingRuntimeError(
                    "tokenizer artifact verification FAILED: engine evidence "
                    f"{engine_tokenizer_sha or '(none)'} != expected "
                    f"{self._tokenizer_sha256}; refusing to serve with an "
                    "unverified tokenizer"
                )
        self._evidence = evidence
        self._loaded_at = time.time()
        return evidence

    def _snapshot_files(self) -> list[tuple[str, int, int]]:
        resolved = self._artifact_dir.resolve()
        return sorted(
            (
                str(path.relative_to(resolved)),
                path.stat().st_size,
                path.stat().st_mtime_ns,
            )
            for path in resolved.rglob("*")
            if path.is_file() and not path.is_symlink()
        )

    def _poison(self, reason: str) -> None:
        """Sticky fail-closed poisoning: only a fresh reload clears it."""
        self._immutable_binding_intact = False
        self._immutable_failure_reason = reason

    def verify_immutability(self) -> bool:
        """Stat-level re-check of the artifact files (fast tier).

        Catches structural drift: added, missing or resized files, and
        rewrites that advanced an mtime. Same-size rewrites within a
        single filesystem mtime tick are invisible to stats - the
        :meth:`reverify_hash` full re-hash is the tier that catches
        content rewrites. Once broken, the binding stays broken until a
        fresh runtime load (sticky fail-closed).
        """
        if self._evidence is None or not self._file_snapshot:
            return self._evidence is not None
        if not self._immutable_binding_intact:
            return False
        current = self._snapshot_files()
        previous = [(s.path, s.size, s.mtime_ns) for s in self._file_snapshot]
        if current == previous:
            return True
        self._poison(
            "artifact files changed after load (path/size/mtime mismatch); "
            "immutable artifact binding is broken and traffic is refused"
        )
        return False

    def reverify_hash(self) -> bool:
        """Full independent re-hash of the artifact directory (slow tier).

        Catches what stats cannot: same-size content rewrites. A mismatch
        poisons the runtime (sticky). A match does NOT clear an existing
        poisoning - only a fresh reload re-establishes the binding.
        """
        if self._evidence is None:
            return False
        try:
            on_disk = hash_weight_files(self._artifact_dir)
        except ArtifactVerificationError:
            self._poison("artifact directory no longer verifiable")
            return False
        if str(on_disk["combined_sha256"]) != self._expected_sha256:
            self._poison(
                "full re-hash no longer matches the expected manifest value"
            )
            return False
        return True

    # ------------------------------------------------------------------
    # Context management
    # ------------------------------------------------------------------
    def _token_count(self, text: str) -> int:
        return int(self._engine.token_count(text))

    def build_bounded_context(
        self, system: str, history: list[dict[str, str]], user_message: str
    ) -> list[dict[str, str]]:
        """Fit the conversation into the engine's context window.

        The system prompt and the latest user message are always kept;
        older turns are dropped oldest-first until the whole conversation
        fits. A SINGLE message larger than the window is refused (honest
        refusal instead of silent truncation).
        """
        window = int(getattr(self._engine, "context_window_tokens", 4096))
        user_tokens = self._token_count(user_message)
        if user_tokens > window:
            raise ServingRuntimeError(
                f"user message alone is ~{user_tokens} tokens which exceeds "
                f"the context window of {window}; refusing instead of "
                "silently truncating"
            )
        system_tokens = self._token_count(system) if system else 0
        kept: list[dict[str, str]] = []
        budget = window - system_tokens - user_tokens
        for turn in reversed(history):
            tokens = self._token_count(turn.get("content", ""))
            if tokens > budget:
                break
            budget -= tokens
            kept.insert(0, turn)
        messages: list[dict[str, str]] = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.extend(kept)
        messages.append({"role": "user", "content": user_message})
        return messages

    # ------------------------------------------------------------------
    # Generation with cancellation and budgets
    # ------------------------------------------------------------------
    def _enforce_ready(self) -> None:
        if self._evidence is None:
            raise ServingRuntimeError("runtime is not loaded; refusing to generate")
        if not self._immutable_binding_intact:
            raise ServingRuntimeError(self._immutable_failure_reason)

    async def generate(
        self,
        *,
        request_id: str,
        messages: list[dict[str, str]],
        max_tokens: int | None = None,
        prompt_builder: object | None = None,
    ) -> AsyncIterator[str]:
        """Stream generation tokens under full resource controls.

        Raises :class:`ServingRuntimeError` (fail-closed) when the runtime
        is not loaded/verified, capacity is exhausted, or the requested
        token budget exceeds the ceiling. Cancellation aborts cleanly and
        is recorded in the health counters.
        """
        self._enforce_ready()
        if len(self._active) >= self._limits.max_concurrent_generations:
            raise ServingRuntimeError(
                "generation capacity exhausted: "
                f"{len(self._active)}/{self._limits.max_concurrent_generations} "
                "active; refusing rather than queueing unbounded work"
            )
        tokens = int(max_tokens or self._limits.max_tokens_per_generation)
        if tokens < 1:
            raise ServingRuntimeError("max_tokens must be positive")
        if tokens > self._limits.max_tokens_per_generation:
            raise ServingRuntimeError(
                f"max_tokens {tokens} exceeds the generation ceiling "
                f"{self._limits.max_tokens_per_generation}"
            )
        prompt = "\n".join(
            f"[{m.get('role', 'user')}] {m.get('content', '')}" for m in messages
        )
        if self._token_count(prompt) > int(
            getattr(self._engine, "context_window_tokens", 4096)
        ):
            raise ServingRuntimeError(
                "prompt exceeds the engine context window after context "
                "management; refusing to generate"
            )
        record = GenerationRecord(request_id=request_id, started_at=time.time())
        self._active[request_id] = record
        self._generations_started += 1
        deadline = time.monotonic() + self._limits.generation_timeout_seconds
        emitted_tokens = 0

        def _should_stop() -> bool:
            """Effective cancellation hook: cancel event OR wall-clock budget.

            The engine consults this inside its generate loop (a
            StoppingCriteria), so cancellation stops the GENERATION
            COMPUTE, not merely the consumed stream.
            """
            return record.cancel_event.is_set() or time.monotonic() > deadline

        def _mark_cancelled() -> None:
            record.outcome = "cancelled"
            self._generations_cancelled += 1

        stream = self._engine.generate_stream(
            prompt, max_tokens=tokens, should_stop=_should_stop
        )
        try:
            async for token in stream:
                if record.cancel_event.is_set():
                    _mark_cancelled()
                    return
                if time.monotonic() > deadline:
                    self._generations_failed += 1
                    self._last_error = "generation exceeded wall-clock budget"
                    raise ServingRuntimeError(
                        "generation exceeded the wall-clock budget; aborted"
                    )
                emitted_tokens += max(1, len(token.split()) or 1)
                if emitted_tokens >= tokens:
                    break
                yield token
        except ServingEngineError as exc:
            # DIRECTIVE 010: a generation that CANNOT run (e.g. a prompt
            # beyond the model's positional capacity) is an honest refusal
            # recorded in the health counters - never a wedged stream.
            self._generations_failed += 1
            self._last_error = str(exc)
            raise ServingRuntimeError(str(exc)) from exc
        try:
            # The stream ended by itself. If the engine stopped because the
            # stop hook fired (explicit cancel, or the wall-clock budget
            # tripped inside the generation compute), count that outcome
            # honestly instead of a false completion.
            if record.cancel_event.is_set():
                _mark_cancelled()
                return
            if time.monotonic() > deadline:
                self._generations_failed += 1
                self._last_error = "generation exceeded wall-clock budget"
                raise ServingRuntimeError(
                    "generation exceeded the wall-clock budget; aborted"
                )
            record.outcome = "completed"
            self._generations_completed += 1
        finally:
            # Consumer disconnect, early break, completion or failure: the
            # cancel event is set (idempotent) so the engine's stop hook
            # ends the underlying generation compute, and the engine
            # stream is closed EXPLICITLY so its cleanup (streamer end +
            # worker join) always runs deterministically. A consumer that
            # vanished mid-stream (no recorded outcome) counts as
            # cancelled - never as completed.
            record.cancel_event.set()
            close = getattr(stream, "aclose", None)
            if callable(close):
                try:
                    await close()
                except Exception as close_error:  # pragma: no cover
                    # Cleanup must never mask the primary outcome; a failed
                    # engine close is recorded as the last error instead.
                    self._last_error = f"engine stream close failed: {close_error}"
            if not record.outcome:
                self._generations_cancelled += 1
                record.outcome = "cancelled-disconnect"
            self._active.pop(request_id, None)

    def cancel(self, request_id: str) -> bool:
        """Cancel a live generation. Returns whether it was active."""
        record = self._active.get(request_id)
        if record is None:
            return False
        record.cancel_event.set()
        return True

    @property
    def active_request_ids(self) -> list[str]:
        return list(self._active)

    # ------------------------------------------------------------------
    # Health monitoring
    # ------------------------------------------------------------------
    @staticmethod
    def _process_rss_kib() -> int | None:
        """Genuine current process RSS in KiB (Linux /proc; fallback: rusage).

        This is a MEASUREMENT, not an estimate: /proc/self/statm reports the
        resident set the kernel actually holds. On non-Linux platforms the
        ``resource`` module's ru_maxrss is used instead (it is a PEAK, and
        the payload says so).
        """
        try:
            statm = Path("/proc/self/statm")
            if statm.exists():
                resident_pages = int(statm.read_text().split()[1])
                page_size = os.sysconf("SC_PAGE_SIZE")
                return int(resident_pages * page_size // 1024)
        except (OSError, ValueError, IndexError):  # pragma: no cover
            pass
        try:
            import resource

            peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
            return int(peak) if peak else None
        except Exception:  # pragma: no cover
            return None

    @staticmethod
    def _process_peak_rss_kib() -> int | None:
        """Genuine PEAK process RSS in KiB via getrusage (Linux: KiB units)."""
        try:
            import resource

            peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
            return int(peak) if peak else None
        except Exception:  # pragma: no cover
            return None

    def health(self) -> dict[str, object]:
        """Liveness payload: the process is up (artifact may not be loaded)."""
        # DIRECTIVE 011 recovery integration: engines that serve through a
        # real subprocess runtime (llama.cpp) report the subprocess memory
        # through optional process_rss_kib/process_peak_rss_kib hooks - the
        # heaviest memory consumer is the engine process, not this app.
        engine_rss: int | None = None
        engine_peak: int | None = None
        rss_hook = getattr(self._engine, "process_rss_kib", None)
        peak_hook = getattr(self._engine, "process_peak_rss_kib", None)
        if callable(rss_hook):
            engine_rss = rss_hook()
        if callable(peak_hook):
            engine_peak = peak_hook()
        return {
            "status": "alive",
            "uptime_seconds": round(time.time() - self._started_at, 1),
            "loaded": self._evidence is not None,
            # DIRECTIVE 010 Task 1: genuine process memory evidence for the
            # staged journey measurements (never estimated, never cached).
            "process_rss_kib": self._process_rss_kib(),
            "peak_rss_kib": self._process_peak_rss_kib(),
            "engine_process_rss_kib": engine_rss,
            "engine_process_peak_rss_kib": engine_peak,
        }

    def ready(self) -> tuple[bool, dict[str, object]]:
        """Readiness: loaded + verified + untampered + capacity available."""
        payload: dict[str, object] = {
            "loaded": self._evidence is not None,
            "immutable_binding_intact": self._immutable_binding_intact,
            "active_generations": len(self._active),
            "capacity": self._limits.max_concurrent_generations,
        }
        if self._evidence is None:
            payload["reason"] = "no artifact loaded"
            return False, payload
        if not self.verify_immutability():
            payload["reason"] = self._immutable_failure_reason
            return False, payload
        if len(self._active) >= self._limits.max_concurrent_generations:
            payload["reason"] = "generation capacity exhausted"
            return False, payload
        return True, payload

    def stats(self) -> dict[str, object]:
        """Full health-monitoring counters."""
        return {
            **self.health(),
            "generations_started": self._generations_started,
            "generations_completed": self._generations_completed,
            "generations_cancelled": self._generations_cancelled,
            "generations_failed": self._generations_failed,
            "generations_active": len(self._active),
            "last_error": self._last_error,
            "engine_kind": getattr(self._engine, "kind", "unknown"),
            "engine_token_counter": getattr(
                self._engine, "token_counter_kind", "unknown"
            ),
            "engine_loaded_dtype": getattr(self._engine, "loaded_dtype", ""),
            "engine_last_template_mode": getattr(
                self._engine, "last_template_mode", ""
            ),
        }

    # ------------------------------------------------------------------
    # Identity - the live proof of loaded weights
    # ------------------------------------------------------------------
    def identity(self) -> dict[str, object]:
        """The loaded-weights proof a NAME can never provide.

        ``artifact_sha256`` here is computed from the bytes the engine
        actually read at load time - not from the model name, not from a
        configuration string. Clients compare this against their trusted
        manifest to prove the serving process genuinely loaded the bound
        weights.
        """
        evidence = self._evidence
        engine_tokenizer_sha = str(
            getattr(evidence, "tokenizer_sha256", "") or ""
        ) if evidence else ""
        return {
            "model": self._served_alias,
            "model_identity": self._identity,
            "model_version": self._version,
            "engine": getattr(self._engine, "kind", "unknown"),
            "engine_is_neural": getattr(self._engine, "kind", "")
            != ARTIFACT_HASH_ENGINE,
            "artifact_sha256": evidence.combined_sha256 if evidence else "",
            "artifact_sha256_source": (
                "computed-from-loaded-bytes" if evidence else "not-loaded"
            ),
            "file_count": evidence.file_count if evidence else 0,
            "total_bytes": evidence.total_bytes if evidence else 0,
            "loaded_at": evidence.loaded_at if evidence else None,
            "artifact_read_mode": (
                evidence.artifact_read_mode if evidence else "not-loaded"
            ),
            "loaded_dtype": (
                getattr(self._engine, "loaded_dtype", "")
                if evidence
                else ""
            ),
            "tokenizer_revision": self._tokenizer_revision,
            "tokenizer_sha256": (
                engine_tokenizer_sha or self._tokenizer_sha256
            ),
            "tokenizer_sha256_source": (
                "engine-tokenizer-evidence"
                if engine_tokenizer_sha
                else ("configured" if self._tokenizer_sha256 else "not-configured")
            ),
            "runtime_config_sha256": self._runtime_config_sha256,
            "immutable_binding_intact": self._immutable_binding_intact,
        }

    def served_model_alias(self) -> str:
        return self._served_alias

    def tokenizer_info(self) -> dict[str, object]:
        return {
            "revision": self._tokenizer_revision,
            "sha256": self._tokenizer_sha256,
            "context_window_tokens": int(
                getattr(self._engine, "context_window_tokens", 4096)
            ),
            "token_counter_kind": getattr(
                self._engine, "token_counter_kind", "unknown"
            ),
        }

    def check_api_key(self, provided: str | None) -> bool:
        """True when no key is configured, or the provided key matches."""
        if not self._api_key:
            return True
        return bool(provided) and provided == self._api_key
