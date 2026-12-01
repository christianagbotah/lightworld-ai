"""Actual publisher GGUF experiment; not an attested production serving bridge."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path
import platform
import secrets
import socket
import statistics
import subprocess
import sys
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

LAB = Path(__file__).resolve().parents[1] / "v1"
sys.path.insert(0, str(LAB))
from bench import read_rows, score
from inference_optimization.tokenizer_probe import PROBE_SET, probe_sha256

GGUF_REV = "bc640142c66e1fdd12af0bd68f40445458f3869b"
GGUF_SHA = "7485fe6f11af29433bc51cab58009521f205840f5b4ae3a32fa7f92e8534fdf5"
RELEASE = "b12864"
RELEASE_SHA = "adc3beb07284b42ebbaa836c3e894801d21e47a7a7e9497b34fc51f07fe1db03"
COMMIT = "2924a0e26b10f75e3f970443d5fca204cea4cae1"
BASE_REV = "1cfa9a7208912126459214e8b04321603b3df60c"
PREFIX = "Follow the requested answer format exactly. Return only the answer.\n"


def sha(path):
    h = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(1024 * 1024):
            h.update(chunk)
    return h.hexdigest()


def require(condition, detail):
    if not condition:
        raise RuntimeError(detail)


def rss_kib(pid):
    for line in Path(f"/proc/{pid}/status").read_text().splitlines():
        if line.startswith("VmHWM:"):
            return int(line.split()[1])
    raise RuntimeError("process peak RSS unavailable")


def main():
    p = argparse.ArgumentParser()
    p.add_argument("work", type=Path)
    args = p.parse_args()
    work = args.work.resolve()
    from transformers import AutoTokenizer
    model = work / "model.gguf"
    archive = work / "llama.tar.gz"
    require(sha(model) == GGUF_SHA, "GGUF digest mismatch")
    require(sha(archive) == RELEASE_SHA, "runtime archive digest mismatch")
    binary, = (work / "runtime").rglob("llama-server")
    tokenizer = AutoTokenizer.from_pretrained(
        str(work / "reference"), local_files_only=True, trust_remote_code=False
    )
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    key = secrets.token_hex(32)
    keyfile = work / "key"
    keyfile.touch(mode=0o600, exist_ok=False)
    keyfile.write_text(key + "\n")
    base = f"http://127.0.0.1:{port}"

    def request(path, payload=None, authenticated=True):
        headers = {"Content-Type": "application/json"}
        if authenticated:
            headers["Authorization"] = "Bearer " + key
        body = None if payload is None else json.dumps(payload).encode()
        return urlopen(Request(base + path, data=body, headers=headers), timeout=90)

    def json_request(path, payload=None, authenticated=True):
        with request(path, payload, authenticated) as response:
            return json.load(response)

    command = [
        str(binary), "-m", str(model), "--host", "127.0.0.1",
        "--port", str(port), "--api-key-file", str(keyfile),
        "--threads", "2", "--threads-batch", "2", "--ctx-size", "2048",
        "--parallel", "2", "--n-gpu-layers", "0",
    ]
    with (work / "server.log").open("wb") as log:
        proc = subprocess.Popen(command, stdout=log, stderr=subprocess.STDOUT)
        try:
            deadline = time.monotonic() + 120
            while True:
                require(proc.poll() is None, "server exited before readiness")
                try:
                    json_request("/health")
                    break
                except (HTTPError, URLError, TimeoutError):
                    require(time.monotonic() < deadline, "server readiness deadline")
                    time.sleep(1)
            try:
                json_request("/v1/models", authenticated=False)
            except HTTPError as error:
                require(error.code == 401, "unexpected anonymous auth response")
            else:
                raise RuntimeError("unauthenticated models request accepted")
            require(bool(json_request("/v1/models").get("data")), "authenticated model list empty")
            try:
                json_request("/completion", {"prompt": "test", "n_predict": 1}, False)
            except HTTPError as error:
                require(error.code == 401, "generation endpoint auth failed")
            else:
                raise RuntimeError("unauthenticated generation accepted")
            out = work / "evidence"
            out.mkdir(exist_ok=False)
            ref_ids = {}
            actual_ids = {}
            diagnostic = {}
            for text in PROBE_SET:
                ref_ids[text] = tokenizer(text, add_special_tokens=False)["input_ids"]
                # Plain text is not a trusted chat template. Measure both
                # parsing modes explicitly and require a consistent policy,
                # rather than picking whichever matches for each individual string.
                actual_ids[text] = json_request("/tokenize", {
                    "content": text, "add_special": False, "parse_special": False
                })["tokens"]
                with_special = json_request("/tokenize", {
                    "content": text, "add_special": False, "parse_special": True
                })["tokens"]
                diagnostic[text] = {
                    "reference": ref_ids[text], "plain": actual_ids[text],
                    "parse_special": with_special,
                }
            (out / "tokenizer_diagnostic.json").write_text(json.dumps({
                "probe_sha256": probe_sha256(), "gguf_sha256": GGUF_SHA,
                "reference_revision": BASE_REV, "runtime_archive_sha256": RELEASE_SHA,
                "probes": diagnostic, "plain_all_match": ref_ids == actual_ids,
                "special_all_match": all(v["reference"] == v["parse_special"]
                                         for v in diagnostic.values()),
            }, indent=2, ensure_ascii=False))
            if ref_ids != actual_ids:
                for text, comparison in diagnostic.items():
                    if comparison["reference"] != comparison["plain"]:
                        print("TOKENIZER MISMATCH", repr(text), comparison, flush=True)
            require(ref_ids == actual_ids, "reference/runtime plain-text tokenizer mismatch")

            def measure(case):
                messages = [{"role": "user", "content": PREFIX + case["prompt"]}]
                rendered = tokenizer.apply_chat_template(
                    messages, tokenize=False, add_generation_prompt=True, enable_thinking=False
                )
                ids = tokenizer(rendered)["input_ids"]
                runtime_ids = json_request("/tokenize", {
                    "content": rendered, "add_special": False, "parse_special": True
                })["tokens"]
                if runtime_ids != ids:
                    print("FULL PROMPT TOKENIZER MISMATCH", case["id"], ids, runtime_ids, flush=True)
                require(runtime_ids == ids, "full prompt tokenizer mismatch")
                start = time.perf_counter()
                first = None
                parts = []
                final = None
                with request("/completion", {
                    "prompt": ids, "n_predict": 24, "temperature": 0,
                    "repeat_penalty": 1.0, "seed": 20261129,
                    "cache_prompt": False, "stream": True,
                }) as response:
                    for raw in response:
                        if not raw.startswith(b"data:"):
                            continue
                        value = raw[5:].strip()
                        if value == b"[DONE]":
                            break
                        event = json.loads(value)
                        content = event.get("content", "")
                        if content:
                            if first is None:
                                first = time.perf_counter() - start
                            parts.append(content)
                        if event.get("stop"):
                            final = event
                elapsed = time.perf_counter() - start
                require(final is not None, "no final streaming event")
                timings = final.get("timings")
                require(isinstance(timings, dict) and timings.get("predicted_n", 0) > 0,
                        "genuine timing evidence missing")
                return {"id": case["id"], "answer": "".join(parts),
                        "seconds": elapsed, "ttft_seconds": first,
                        "generated_tokens": timings["predicted_n"], "timings": timings}

            cases = read_rows(LAB / "cases.jsonl")
            predictions = []
            for case in cases:
                result = measure(case)
                predictions.append(result)
                print(case["id"], result["seconds"], flush=True)
            start = time.perf_counter()
            with ThreadPoolExecutor(max_workers=2) as executor:
                concurrent = list(executor.map(measure, cases[:2]))
            concurrent_elapsed = time.perf_counter() - start
            report = {
                "experiment": "LUMI-CPU-OPTIM-001",
                "scope": "publisher quantized GGUF research only; not production qualification",
                "gguf_repo": "Qwen/Qwen3-4B-GGUF", "gguf_revision": GGUF_REV,
                "gguf_sha256": sha(model), "gguf_bytes": model.stat().st_size,
                "reference_base_revision": BASE_REV,
                "provenance_limit": "publisher GGUF; conversion equivalence to exact BF16 snapshot not independently proved",
                "runtime_release": RELEASE, "runtime_commit": COMMIT,
                "runtime_archive_sha256": sha(archive), "server_binary_sha256": sha(binary),
                "runner_sha256": sha(Path(__file__)), "benchmark_sha256": sha(LAB / "cases.jsonl"),
                "reference_files": {p.name: sha(p) for p in sorted((work / "reference").iterdir())},
                "tokenizer_probe_sha256": probe_sha256(), "tokenizer_verified": True,
                "plain_probe_parse_special": False, "trusted_template_parse_special": True,
                "reference_probe_ids": ref_ids, "runtime_probe_ids": actual_ids,
                "authenticated_models_and_completion": True,
                "threads": 2, "parallel_slots": 2, "context_size": 2048, "max_new_tokens": 24,
                "cpu": platform.machine(), "platform": platform.platform(),
                "score": score(cases, predictions), "predictions": predictions,
                "mean_generation_seconds": statistics.mean(p["seconds"] for p in predictions),
                "mean_ttft_seconds": statistics.mean(
                    p["ttft_seconds"] for p in predictions if p["ttft_seconds"] is not None
                ),
                "peak_server_rss_kib": rss_kib(proc.pid),
                "concurrent": {"requests": concurrent, "wall_seconds": concurrent_elapsed,
                               "aggregate_tokens_per_second": sum(
                                   p["generated_tokens"] for p in concurrent
                               ) / concurrent_elapsed},
            }
            (out / "result.json").write_text(json.dumps(report, indent=2))
            print(json.dumps({k: v for k, v in report.items() if k not in (
                "predictions", "reference_probe_ids", "runtime_probe_ids", "concurrent"
            )}, indent=2), flush=True)
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
            keyfile.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
