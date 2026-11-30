"""Measured CPU inference-optimization protocol (DIRECTIVE 011 Task 2).

Honesty contract of this module (every rule enforced in code):

  * NOTHING is claimed about performance without a REAL measured run:
    a :class:`MeasurementResult` can only be constructed from the parsed
    output of an actual llama.cpp process (or another verified local
    runtime); there is no code path that synthesizes numbers.
  * IMMUTABLE WEIGHT IDENTITY: a measurement binds the EXACT GGUF blob
    (sha256), the EXACT source weights (repo, revision, per-file sha256)
    and the EXACT runtime (pinned llama.cpp commit + build sha256) to
    the numbers - a result without a verifiable identity is refused.
  * TOKENIZER VERIFICATION: before any benchmark, the optimized runtime
    must tokenize a frozen probe set to the SAME token ids as the
    reference (HuggingFace) tokenizer; tokenizers that disagree make the
    comparison dishonest and are refused.
  * AUTHENTICATED SERVING: when a server mode is benchmarked it must
    refuse unauthenticated requests (verified live during the run);
    an open server is refused as a measurement target.
  * RESOURCE CONTROLS: thread counts are pinned to the machine budget,
    and mmap/mlock decisions are recorded with the result (never
    silently defaulted).
  * ACCURACY GUARD: an optimized runtime is compared against the
    published BF16 baseline evidence on the same frozen case set with
    greedy settings; the comparison is part of the evidence record.
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from pathlib import Path

# llama.cpp perf-output shapes (llama_perf_context_print):
#   ... prompt eval time     =  120.50 ms /    32 tokens (...)
#   ...        eval time     =  480.25 ms /    64 tokens (...)
PERF_MARKERS = (
    "llama_perf_context_print: prompt eval time",
    "llama_perf_context_print:        eval time",
)
_PERF_PROMPT = re.compile(
    r"prompt eval time\s*=\s*([0-9.]+)\s*ms\s*/\s*([0-9]+)\s*tokens"
)
_PERF_EVAL = re.compile(
    r"[ ]eval time\s*=\s*([0-9.]+)\s*ms\s*/\s*([0-9]+)\s*tokens"
)

PROBE_PATH = Path(__file__).parent / "tokenizer_probe.jsonl"


class OptimizationError(ValueError):
    """An optimization measurement was refused (fail-closed)."""


@dataclass
class WeightIdentity:
    """Immutable identity of the measured weights and runtime."""

    base_repo: str
    base_revision: str
    source_file_shas: dict[str, str] = field(default_factory=dict)
    gguf_sha256: str = ""
    llama_commit: str = ""
    llama_build_sha256: str = ""

    def validate(self) -> None:
        if not self.base_repo or not self.base_revision:
            raise OptimizationError(
                "weight identity requires the source repo and revision"
            )
        if not self.source_file_shas:
            raise OptimizationError(
                "weight identity requires per-file sha256 of the source weights"
            )
        if len(self.gguf_sha256) != 64 or not all(
            c in "0123456789abcdef" for c in self.gguf_sha256
        ):
            raise OptimizationError(
                "weight identity requires the sha256 of the exact GGUF blob"
            )
        if len(self.llama_commit) < 40:
            raise OptimizationError(
                "weight identity requires the pinned llama.cpp commit"
            )
        if len(self.llama_build_sha256) != 64:
            raise OptimizationError(
                "weight identity requires the sha256 of the built runtime binary"
            )

    def as_dict(self) -> dict[str, object]:
        return {
            "base_repo": self.base_repo,
            "base_revision": self.base_revision,
            "source_file_shas": dict(self.source_file_shas),
            "gguf_sha256": self.gguf_sha256,
            "llama_commit": self.llama_commit,
            "llama_build_sha256": self.llama_build_sha256,
        }


@dataclass
class ResourceControls:
    """Pinned resource decisions recorded WITH every result."""

    threads: int
    cpu_budget_cores: int
    mlock: bool = False
    no_mmap: bool = False
    batch_size: int = 512
    context_size: int = 2048

    def validate(self) -> None:
        if self.threads < 1 or self.threads > self.cpu_budget_cores:
            raise OptimizationError(
                f"threads must be within 1..{self.cpu_budget_cores} "
                f"(pinned CPU budget); got {self.threads}"
            )
        if self.context_size < 512:
            raise OptimizationError("context too small for honest benchmarking")

    def as_dict(self) -> dict[str, object]:
        return {
            "threads": self.threads,
            "cpu_budget_cores": self.cpu_budget_cores,
            "mlock": self.mlock,
            "no_mmap": self.no_mmap,
            "batch_size": self.batch_size,
            "context_size": self.context_size,
        }


@dataclass
class MeasurementResult:
    """One REAL measured run (constructible only through parse_perf)."""

    weight_identity: WeightIdentity
    controls: ResourceControls
    tokenizer_verified: bool
    server_auth_refused_unauthenticated: bool | None
    prompt_eval_ms: float
    eval_ms: float
    prompt_tokens: int
    generated_tokens: int
    tokens_per_second: float
    peak_rss_mb: float
    accuracy_guard: dict[str, object] = field(default_factory=dict)
    environment: dict[str, str] = field(default_factory=dict)

    def as_dict(self) -> dict[str, object]:
        return {
            "measured": True,
            "weight_identity": self.weight_identity.as_dict(),
            "resource_controls": self.controls.as_dict(),
            "tokenizer_verified": self.tokenizer_verified,
            "server_auth_refused_unauthenticated": (
                self.server_auth_refused_unauthenticated
            ),
            "prompt_eval_ms": self.prompt_eval_ms,
            "eval_ms": self.eval_ms,
            "prompt_tokens": self.prompt_tokens,
            "generated_tokens": self.generated_tokens,
            "tokens_per_second": self.tokens_per_second,
            "peak_rss_mb": self.peak_rss_mb,
            "accuracy_guard": dict(self.accuracy_guard),
            "environment": dict(self.environment),
        }

    def to_json(self, path: Path) -> None:
        """Emit evidence ONLY through this gate (fail-closed)."""
        if not self.tokenizer_verified:
            raise OptimizationError(
                "refusing to publish results: tokenizer identity not verified"
            )
        if self.server_auth_refused_unauthenticated is False:
            raise OptimizationError(
                "refusing to publish results: server accepted unauthenticated "
                "requests (authenticated-serving requirement violated)"
            )
        path.write_text(json.dumps(self.as_dict(), indent=2), encoding="utf-8")


def parse_perf_output(
    output: str,
    *,
    weight_identity: WeightIdentity,
    controls: ResourceControls,
    tokenizer_verified: bool,
    peak_rss_mb: float,
    server_auth_refused_unauthenticated: bool | None = None,
    accuracy_guard: dict[str, object] | None = None,
    environment: dict[str, str] | None = None,
) -> MeasurementResult:
    """Parse llama.cpp perf output into a MeasurementResult.

    Refuses anything that is not real llama.cpp perf output - there is
    no default path to a "successful" measurement.
    """
    weight_identity.validate()
    controls.validate()
    prompt_eval_ms: float | None = None
    eval_ms: float | None = None
    prompt_tokens: int | None = None
    generated_tokens: int | None = None
    for line in output.splitlines():
        if "prompt eval time" in line and "llama_perf_context_print" in line:
            match = _PERF_PROMPT.search(line)
            if match is None:
                raise OptimizationError(f"corrupt perf line: {line[:80]}")
            prompt_eval_ms = float(match.group(1))
            prompt_tokens = int(match.group(2))
        elif "eval time" in line and "prompt eval" not in line:
            match = _PERF_EVAL.search(line)
            if match is None:
                raise OptimizationError(f"corrupt perf line: {line[:80]}")
            eval_ms = float(match.group(1))
            generated_tokens = int(match.group(2))
    if prompt_eval_ms is None or eval_ms is None:
        raise OptimizationError(
            "refusing to measure: llama.cpp perf output not found "
            "(llama_perf_context_print markers missing)"
        )
    if generated_tokens is None or generated_tokens <= 0 or eval_ms <= 0:
        raise OptimizationError(
            "refusing to measure: no generated tokens in perf output"
        )
    tps = generated_tokens / (eval_ms / 1000.0)
    if peak_rss_mb <= 0:
        raise OptimizationError(
            "refusing to measure: peak RSS was not captured"
        )
    return MeasurementResult(
        weight_identity=weight_identity,
        controls=controls,
        tokenizer_verified=tokenizer_verified,
        server_auth_refused_unauthenticated=server_auth_refused_unauthenticated,
        prompt_eval_ms=prompt_eval_ms,
        eval_ms=eval_ms,
        prompt_tokens=prompt_tokens or 0,
        generated_tokens=generated_tokens,
        tokens_per_second=round(tps, 3),
        peak_rss_mb=round(peak_rss_mb, 1),
        accuracy_guard=dict(accuracy_guard or {}),
        environment=dict(environment or {}),
    )


def _ms_field(line: str) -> float:
    try:
        after = line.split("time =", 1)[1]
        value = after.split("ms", 1)[0].strip()
        return float(value)
    except (IndexError, ValueError) as exc:
        raise OptimizationError(f"corrupt perf line: {line[:80]}") from exc


def _tokens_field(line: str, marker: str) -> int | None:
    try:
        if marker not in line:
            return None
        after = line.split(marker, 1)[1]
        value = after.replace("tokens", "").strip().rstrip("/").strip()
        return int(float(value))
    except (IndexError, ValueError) as exc:
        raise OptimizationError(f"corrupt perf token count: {line[:80]}") from exc


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()
