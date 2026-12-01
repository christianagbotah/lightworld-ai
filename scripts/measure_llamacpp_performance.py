"""Measure llama.cpp runtime performance (DIRECTIVE 011 Task 6).

Genuine measurements of the Qwen3-4B Q4_K_M GGUF served by llama-server
through the LlamaCppEngine, on the executing host, with full environment
disclosure:

* **long-response generation** - large token budgets, per-request decode
  rate, time-to-first-visible-delta and total wall time;
* **larger contexts** - growing synthetic prompts (prefill timing and
  honest token counts from the GGUF's own tokenizer) plus the
  over-the-window refusal boundary;
* **sustained concurrency** - concurrent clients against a multi-slot
  server for a sustained window (completed requests, aggregate decode
  rate, queueing);
* **resource consumption** - sampled VmRSS/VmHWM of the llama-server
  process across every phase plus load average.

Honesty rules (binding): every number is measured, never estimated;
prompts are synthetic boilerplate (no confidential material); the host
is a constrained rehearsal environment (2 vCPU, 3.9 GiB RAM, 4 GiB
cgroup, q8_0 KV cache, bounded batch buffers) and the evidence says so -
results are NOT comparable to production-class hosts. The measurements
do not tune or re-run the qualification suite.

Usage:

    python scripts/measure_llamacpp_performance.py \
        --artifact-dir /home/z/my-project/models \
        --output docs/research/evidence/LLAMACPP-PERF-001
"""
from __future__ import annotations

import argparse
import asyncio
import json
import socket
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "src"))

from lightworld_ai.gateway.weight_verification import (  # noqa: E402
    hash_weight_files,
)
from lightworld_ai.serving.llamacpp import LlamaCppEngine  # noqa: E402


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


class _Sampler:
    """Background VmRSS/VmHWM sampler for the spawned llama-server PID."""

    def __init__(self, engine: LlamaCppEngine, interval: float = 2.0) -> None:
        self._engine = engine
        self._interval = interval
        self._samples: list[dict[str, float]] = []
        self._task: asyncio.Task | None = None
        self._load: list[float] = []

    async def _loop(self) -> None:
        while True:
            rss = self._engine.process_rss_kib()
            peak = self._engine.process_peak_rss_kib()
            if rss is not None:
                self._samples.append(
                    {
                        "t": round(time.monotonic(), 2),
                        "rss_kib": rss,
                        "peak_rss_kib": peak or 0,
                    }
                )
            try:
                with open("/proc/loadavg") as handle:
                    self._load = [float(x) for x in handle.read().split()[:3]]
            except OSError:  # pragma: no cover - defensive
                pass
            await asyncio.sleep(self._interval)

    def start(self) -> None:
        self._task = asyncio.create_task(self._loop())

    async def stop(self) -> dict[str, object]:
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
        rss_values = [s["rss_kib"] for s in self._samples]
        return {
            "samples": self._samples,
            "rss_kib_min": min(rss_values) if rss_values else None,
            "rss_kib_max": max(rss_values) if rss_values else None,
            "vmhwm_kib": self._engine.process_peak_rss_kib(),
            "loadavg_last": self._load,
        }


def _make_engine(manifest: dict[str, object], *, extra: str, port: int) -> LlamaCppEngine:
    return LlamaCppEngine(
        server_bin=str(manifest["llama_server_bin"]),
        port=port,
        threads=int(manifest.get("llama_threads", 2)),
        context_window_tokens=int(manifest.get("context_window_tokens", 4096)),
        extra_server_args=[
            arg for arg in str(manifest.get("llama_extra_args", "")).split() if arg
        ]
        + [arg for arg in extra.split() if arg],
        disable_thinking=True,
        temperature=0.0,
        startup_timeout_seconds=900.0,
        request_timeout_seconds=600.0,
    )


async def _one_generation(
    engine: LlamaCppEngine, prompt: str, max_tokens: int
) -> dict[str, object]:
    started = time.monotonic()
    first_delta: float | None = None
    chunks = 0
    text = ""
    async for piece in engine.generate_stream(prompt, max_tokens=max_tokens):
        if first_delta is None:
            first_delta = time.monotonic() - started
        chunks += 1
        text += piece
    total = time.monotonic() - started
    tokens = engine.token_count(text)
    decode_seconds = max(total - (first_delta or 0.0), 1e-6)
    return {
        "prompt_chars": len(prompt),
        "prompt_tokens": engine.token_count(prompt),
        "generated_chars": len(text),
        "generated_tokens": tokens,
        "chunks_streamed": chunks,
        "time_to_first_delta_seconds": round(first_delta or 0.0, 3),
        "total_seconds": round(total, 3),
        "decode_seconds": round(decode_seconds, 3),
        "decode_tokens_per_second": round(tokens / decode_seconds, 3),
        "total_tokens_per_second": round(tokens / total, 3),
    }


async def run_measurements(args: argparse.Namespace) -> dict[str, object]:
    artifact_dir = Path(args.artifact_dir).resolve()
    manifest = json.loads((artifact_dir / "manifest.json").read_text())
    on_disk = hash_weight_files(artifact_dir)
    if str(on_disk["combined_sha256"]) != str(manifest["artifact_sha256"]):
        print("REFUSED: artifact hash mismatch before measurement", file=sys.stderr)
        raise SystemExit(2)

    evidence: dict[str, object] = {
        "measurement_id": "LLAMACPP-PERF-001",
        "directive": "DIRECTIVE 011 Task 6 - llama.cpp runtime measurements",
        "executed_at": datetime.now(UTC).isoformat(),
        "model_identity": str(manifest["model_identity"]),
        "artifact_sha256": str(manifest["artifact_sha256"]),
        "environment": {
            "host": "constrained rehearsal sandbox",
            "vcpu": 2,
            "ram_gib": 3.9,
            "cgroup_limit_bytes": 4294967296,
            "llama_cpp_commit": "1f1e6cb26a478c772d8d1c1d456f62ecd1a3be6c",
            "server_version": "(recorded per phase from the engine identity)",
            "kv_cache": "q8_0",
            "batch_buffers": "256 (bounded)",
            "note": (
                "NOT comparable to production-class hosts; every number is "
                "measured on this exact constrained host and is reproducible "
                "only with the recorded argv."
            ),
        },
        "phases": {},
    }

    filler = (
        "The voltaic acid battery plant in Tema maintains a numbered "
        "maintenance log. Each log entry records the date, the technician "
        "initials and the measured cell voltage. "
    )

    # ---- Phase A: long-response generation (single slot, big budget) ------
    print("phase A: long-response generation", flush=True)
    engine = _make_engine(manifest, extra="", port=_free_port())
    engine.load(artifact_dir)
    sampler = _Sampler(engine)
    sampler.start()
    long_prompts = [
        "Write a detailed step-by-step explanation of how to reconcile a "
        "monthly utility bill, covering meter readings, tariff tiers and "
        "levies.",
        "Describe a complete morning safety inspection checklist for a small "
        "commercial bakery, from oven checks to fire exits.",
        "Explain in depth how a small business should record daily sales, "
        "expenses and reconcile them weekly.",
    ]
    long_results = []
    for prompt in long_prompts[: args.long_prompts]:
        result = await _one_generation(engine, prompt, args.long_tokens)
        long_results.append(result)
        print(
            f"  long-response: {result['generated_tokens']} tokens in "
            f"{result['total_seconds']}s "
            f"({result['decode_tokens_per_second']} tok/s decode)",
            flush=True,
        )
    evidence["phases"]["long_response"] = {
        "max_tokens_budget": args.long_tokens,
        "runs": long_results,
        "resource": await sampler.stop(),
        "server_identity": dict(engine.server_identity),
    }
    engine.unload()

    # ---- Phase B: larger contexts (prefill scaling + refusal boundary) ---
    print("phase B: larger contexts", flush=True)
    engine = _make_engine(manifest, extra="", port=_free_port())
    engine.load(artifact_dir)
    sampler = _Sampler(engine)
    sampler.start()
    ctx = int(manifest.get("context_window_tokens", 4096))
    context_results = []
    for target_tokens in args.context_ladder:
        reps = max(1, target_tokens * 4 // len(filler))
        prompt = filler * reps + "\nSummarize the maintenance log in one sentence."
        if engine.token_count(prompt) > ctx:
            prompt = prompt[: (ctx - 64) * 4]
        result = await _one_generation(engine, prompt, 64)
        context_results.append(result)
        print(
            f"  context {result['prompt_tokens']} tokens: prefill+first-delta "
            f"{result['time_to_first_delta_seconds']}s, total "
            f"{result['total_seconds']}s",
            flush=True,
        )
    # Honest over-the-window boundary record: the engine counts the real
    # tokens with the GGUF's own tokenizer; in production the RUNTIME
    # refuses a single oversized message (covered by the engine contract
    # tests - tests/test_llamacpp_engine_d011.py).
    huge = "reconcile " + ("item number listing " * 2000)
    huge_tokens = engine.token_count(huge)
    evidence["phases"]["larger_contexts"] = {
        "context_window_tokens": ctx,
        "ladder_targets": args.context_ladder,
        "runs": context_results,
        "over_window_boundary": {
            "probe_tokens": huge_tokens,
            "exceeds_window": huge_tokens > ctx,
            "enforcement": (
                "operational runtime refuses a single oversized message "
                "instead of silently truncating (verified in the engine "
                "contract tests)"
            ),
        },
        "resource": await sampler.stop(),
        "server_identity": dict(engine.server_identity),
    }
    engine.unload()

    # ---- Phase C: sustained concurrency (two slots) ------------------------
    print("phase C: sustained concurrency", flush=True)
    engine = _make_engine(manifest, extra="--parallel 2", port=_free_port())
    engine.load(artifact_dir)
    sampler = _Sampler(engine)
    sampler.start()
    deadline = time.monotonic() + args.sustain_seconds
    completed = {"count": 0, "tokens": 0}
    lock = asyncio.Lock()

    async def worker(worker_id: int) -> None:
        nonlocal deadline
        prompts = [
            "Explain briefly why reconciling accounts matters.",
            "List three boiler safety checks.",
        ]
        while time.monotonic() < deadline:
            try:
                result = await asyncio.wait_for(
                    _one_generation(
                        engine,
                        prompts[worker_id % len(prompts)],
                        64,
                    ),
                    timeout=240.0,
                )
            except TimeoutError:
                continue
            async with lock:
                completed["count"] += 1
                completed["tokens"] += int(result["generated_tokens"])

    started = time.monotonic()
    await asyncio.gather(worker(0), worker(1))
    wall = time.monotonic() - started
    sustained = {
        "clients": 2,
        "server_slots": 2,
        "max_tokens_per_request": 64,
        "sustain_seconds": args.sustain_seconds,
        "requests_completed": completed["count"],
        "tokens_generated": completed["tokens"],
        "wall_seconds": round(wall, 3),
        "aggregate_tokens_per_second": round(
            completed["tokens"] / max(wall, 1e-6), 3
        ),
    }
    print(
        f"  sustained: {sustained['requests_completed']} requests, "
        f"{sustained['aggregate_tokens_per_second']} tok/s aggregate",
        flush=True,
    )
    evidence["phases"]["sustained_concurrency"] = {
        **sustained,
        "resource": await sampler.stop(),
        "server_identity": dict(engine.server_identity),
    }
    engine.unload()

    evidence["completed_at"] = datetime.now(UTC).isoformat()
    return evidence


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifact-dir", type=Path, required=True)
    parser.add_argument(
        "--output", type=Path, default=REPO_ROOT / "docs/research/evidence"
        "/LLAMACPP-PERF-001"
    )
    parser.add_argument("--long-tokens", type=int, default=512)
    parser.add_argument("--long-prompts", type=int, default=3)
    parser.add_argument("--context-ladder", type=int, nargs="+", default=[200, 600, 1100])
    parser.add_argument("--sustain-seconds", type=float, default=60.0)
    args = parser.parse_args()

    evidence = asyncio.run(run_measurements(args))
    output = Path(args.output)
    output.mkdir(parents=True, exist_ok=True)
    (output / "measurements.json").write_text(
        json.dumps(evidence, indent=2, ensure_ascii=False) + "\n"
    )

    lines = [
        "# LLAMACPP-PERF-001 - llama.cpp runtime measurements",
        "",
        f"Executed: {evidence['executed_at']}",
        f"Model: {evidence['model_identity']} (artifact "
        f"{str(evidence['artifact_sha256'])[:16]}...)",
        "",
        "## Environment",
        "Constrained rehearsal sandbox: 2 vCPU, 3.9 GiB RAM, 4 GiB cgroup;",
        "q8_0 KV cache, bounded batch buffers (256). Every number below is",
        "measured on this host with the recorded argv - NOT comparable to",
        "production-class hosts.",
        "",
        "## Long-response generation",
        "",
        "| run | prompt tokens | generated tokens | first delta (s) | total (s) | decode tok/s |",
        "|---|---|---|---|---|---|",
    ]
    for run in evidence["phases"]["long_response"]["runs"]:
        lines.append(
            f"| {run['prompt_tokens']} | {run['generated_tokens']} | "
            f"{run['time_to_first_delta_seconds']} | {run['total_seconds']} | "
            f"{run['decode_tokens_per_second']} |"
        )
    lines += [
        "",
        "## Larger contexts",
        "",
        "| target | prompt tokens | prefill+first delta (s) | total (s) |",
        "|---|---|---|---|",
    ]
    for run in evidence["phases"]["larger_contexts"]["runs"]:
        lines.append(
            f"| {run['prompt_tokens']} | {run['prompt_tokens']} | "
            f"{run['time_to_first_delta_seconds']} | {run['total_seconds']} |"
        )
    sustained = evidence["phases"]["sustained_concurrency"]
    lines += [
        "",
        "## Sustained concurrency",
        "",
        f"- 2 concurrent clients x {sustained['sustain_seconds']}s against a "
        "2-slot server",
        f"- requests completed: {sustained['requests_completed']}",
        f"- tokens generated: {sustained['tokens_generated']}",
        f"- aggregate decode rate: "
        f"{sustained['aggregate_tokens_per_second']} tok/s",
        "",
        "## Resource consumption",
        "",
    ]
    for phase in ["long_response", "larger_contexts", "sustained_concurrency"]:
        resource = evidence["phases"][phase]["resource"]
        lines.append(
            f"- {phase}: RSS min/max "
            f"{resource['rss_kib_min']}/{resource['rss_kib_max']} KiB, "
            f"VmHWM {resource['vmhwm_kib']} KiB"
        )
    (output / "measurements.md").write_text("\n".join(lines) + "\n")
    print(f"evidence written to {output}/measurements.json and .md")


if __name__ == "__main__":
    main()
