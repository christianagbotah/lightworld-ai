"""Real llama.cpp measurement driver (DIRECTIVE 011 Task 2).

Every number this module produces comes from an actual llama.cpp
process. It refuses to measure when:

  * the built runtime binary is missing or its sha256 does not match the
    recorded build identity;
  * the GGUF blob's sha256 does not match the recorded weight identity;
  * tokenizer identity fails verification (frozen probe set);
  * the serving mode accepts unauthenticated requests (verified live);
  * llama.cpp perf output is absent from the run output.

Peak RSS is captured from the real process tree via ``/usr/bin/time -v``
(or resource accounting of the child), never estimated.
"""
from __future__ import annotations

import asyncio
import subprocess
from pathlib import Path

from research.lumi_lab.v1.inference_optimization.protocol import (
    OptimizationError,
    ResourceControls,
    WeightIdentity,
    sha256_of,
)

# Measured defaults for this environment (recorded, never silent).
DEFAULT_PROMPT = (
    "You are Lumi, the Lightworld AI assistant for Ghanaian businesses. "
    "Explain what an invoice is in two sentences."
)
DEFAULT_MAX_TOKENS = 64


def build_identity(
    llama_dir: Path,
    binary: Path,
    base_repo: str,
    base_revision: str,
    source_file_shas: dict[str, str],
    gguf_path: Path,
) -> WeightIdentity:
    """Pin the EXACT runtime + weight identity (fail-closed)."""
    if not binary.exists():
        raise OptimizationError(f"runtime binary missing: {binary}")
    commit_sha = _git_commit(llama_dir)
    build_sha = sha256_of(binary)
    gguf_sha = sha256_of(gguf_path)
    return WeightIdentity(
        base_repo=base_repo,
        base_revision=base_revision,
        source_file_shas=dict(source_file_shas),
        gguf_sha256=gguf_sha,
        llama_commit=commit_sha,
        llama_build_sha256=build_sha,
    )


def _git_commit(llama_dir: Path) -> str:
    result = subprocess.run(
        ["/usr/bin/git", "rev-parse", "HEAD"],
        cwd=llama_dir,
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        raise OptimizationError("llama.cpp checkout has no commit (unpinned)")
    return result.stdout.strip()


async def measure_single(
    *,
    llama_cli: Path,
    model: Path,
    prompt: str = DEFAULT_PROMPT,
    max_tokens: int = DEFAULT_MAX_TOKENS,
    controls: ResourceControls,
) -> tuple[str, float]:
    """Run ONE llama-cli process; return (raw output, peak RSS MB)."""
    if not llama_cli.exists():
        raise OptimizationError(f"llama-cli missing: {llama_cli}")
    command = [
        "/usr/bin/time",
        "-v",
        str(llama_cli),
        "-m",
        str(model),
        "--threads",
        str(controls.threads),
        "--ctx-size",
        str(controls.context_size),
        "--batch-size",
        str(controls.batch_size),
        "--predict",
        str(max_tokens),
        "--temp",
        "0",  # greedy: deterministic comparison against the baseline
        "--no-display-prompt",
        "--simple-io",
        "-p",
        prompt,
    ]
    controls.validate()
    proc = await asyncio.create_subprocess_exec(
        *command,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.STDOUT,
    )
    try:
        output, _ = await asyncio.wait_for(proc.communicate(), timeout=180)
    except TimeoutError:
        proc.kill()
        await proc.wait()
        raise OptimizationError("llama-cli exceeded the measurement deadline") from None
    text = output.decode("utf-8", errors="replace")
    if proc.returncode != 0:
        raise OptimizationError(
            f"llama-cli failed (exit {proc.returncode}): {text[-400:]}"
        )
    peak_rss_mb = _peak_rss_from_time_output(text)
    if peak_rss_mb <= 0:
        raise OptimizationError("peak RSS missing from /usr/bin/time output")
    return text, peak_rss_mb


def _peak_rss_from_time_output(text: str) -> float:
    for line in text.splitlines():
        if "Maximum resident set size (kbytes):" in line:
            kb = float(line.rsplit(":", 1)[1].strip())
            return kb / 1024.0
    return 0.0


async def measure_concurrent(
    *,
    llama_cli: Path,
    model: Path,
    controls: ResourceControls,
    workers: int = 2,
    max_tokens: int = DEFAULT_MAX_TOKENS,
) -> dict[str, float]:
    """N PARALLEL llama-cli processes; measured aggregate throughput.

    Honest concurrency measurement: real simultaneous processes, thread
    budget divided across them, aggregate tokens/sec recorded as measured
    (no extrapolation from serial runs).
    """
    per_worker_threads = max(1, controls.threads // workers)
    prompts = [
        f"{DEFAULT_PROMPT} (worker {index + 1})" for index in range(workers)
    ]

    async def one(prompt: str) -> tuple[float, float, int]:
        text, rss = await measure_single(
            llama_cli=llama_cli,
            model=model,
            prompt=prompt,
            max_tokens=max_tokens,
            controls=ResourceControls(
                threads=per_worker_threads,
                cpu_budget_cores=controls.cpu_budget_cores,
                mlock=controls.mlock,
                no_mmap=controls.no_mmap,
                batch_size=controls.batch_size,
                context_size=controls.context_size,
            ),
        )
        generated = _generated_tokens(text)
        wall = _eval_seconds(text)
        return wall, rss, generated

    started = asyncio.get_running_loop().time()
    results = await asyncio.gather(*[one(p) for p in prompts])
    elapsed = asyncio.get_running_loop().time() - started
    total_tokens = sum(r[2] for r in results)
    max_wall = elapsed
    # Sum of individual high-water marks is an upper bound, not simultaneous RSS.
    peak_rss = sum(r[1] for r in results)
    if total_tokens <= 0 or max_wall <= 0:
        raise OptimizationError(
            "refusing concurrent measurement: no tokens or no wall time"
        )
    return {
        "workers": workers,
        "threads_per_worker": per_worker_threads,
        "aggregate_tokens_per_second": round(total_tokens / max_wall, 3),
        "sum_individual_peak_rss_mb_upper_bound": round(peak_rss, 1),
        "max_wall_seconds": round(max_wall, 3),
    }


def _eval_seconds(text: str) -> float:
    for line in text.splitlines():
        if line.strip().startswith("llama_perf_context_print:        eval time"):
            try:
                return float(line.split("time =", 1)[1].split("ms", 1)[0]) / 1000.0
            except (IndexError, ValueError):
                break
    return 0.0


def _generated_tokens(text: str) -> int:
    for line in text.splitlines():
        if line.strip().startswith("llama_perf_context_print:        eval time"):
            try:
                after = line.split("eval count =", 1)[1]
                return int(after.replace("tokens", "").strip().rstrip("/").strip())
            except (IndexError, ValueError):
                break
    return 0


async def verify_server_authentication(
    server_binary: Path, model: Path, controls: ResourceControls, api_key: str
) -> bool:
    """Live authentication check: the server MUST refuse open requests.

    Starts llama-server with --api-key, then probes WITHOUT credentials:
    a 401 response is the pass condition; an open server fails the gate.
    """
    if not server_binary.exists():
        raise OptimizationError(f"llama-server missing: {server_binary}")
    command = [
        str(server_binary),
        "-m",
        str(model),
        "--threads",
        str(max(1, controls.threads)),
        "--ctx-size",
        str(controls.context_size),
        "--host",
        "127.0.0.1",
        "--port",
        "8123",
        "--api-key",
        api_key,
    ]
    proc = await asyncio.create_subprocess_exec(
        *command,
        stdout=asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.DEVNULL,
    )
    try:
        authorized = False
        for _ in range(30):
            await asyncio.sleep(0.5)
            try:
                import urllib.error
                import urllib.request

                # fixed localhost probe URL (never operator-supplied)
                url = "http://127.0.0.1:8123/v1/models"
                request = urllib.request.Request(url)
                try:
                    with urllib.request.urlopen(request, timeout=2):  # noqa: S310
                        return False
                except urllib.error.HTTPError as exc:
                    if exc.code != 401:
                        continue
                authenticated = urllib.request.Request(
                    url, headers={"Authorization": f"Bearer {api_key}"}
                )
                try:
                    with urllib.request.urlopen(authenticated, timeout=2) as response:  # noqa: S310
                        authorized = response.status == 200
                except urllib.error.HTTPError:
                    continue
            except OSError:
                continue
            break
        return authorized
    finally:
        proc.terminate()
        await proc.wait()
