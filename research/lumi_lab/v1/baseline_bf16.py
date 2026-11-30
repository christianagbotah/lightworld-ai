"""Offline text-model baseline runner. No network, remote code or pickle weights."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import resource
import time

from bench import ROOT, read_rows, score

ALLOWED = {"HuggingFaceTB/SmolLM2-135M-Instruct", "Qwen/Qwen3-0.6B", "Qwen/Qwen3-1.7B", "Qwen/Qwen3-4B", "Qwen/Qwen3-8B"}
PROMPT_PREFIX = "Follow the requested answer format exactly. Return only the answer.\n"


def sha256(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def verify_snapshot(root, manifest):
    if Path(root).is_symlink():
        raise ValueError("snapshot root symlink prohibited")
    root = Path(root).resolve()
    if manifest.get("model_id") not in ALLOWED:
        raise ValueError("model not in text baseline allowlist")
    if not re.fullmatch("[0-9a-f]{40}", manifest.get("revision", "")):
        raise ValueError("immutable upstream revision required")
    if manifest.get("license") != "Apache-2.0":
        raise ValueError("expected reviewed publisher license identifier")
    files = manifest.get("files")
    if not isinstance(files, dict) or not files or "config.json" not in files or "tokenizer_config.json" not in files:
        raise ValueError("complete snapshot manifest required")
    if not any(x.endswith(".safetensors") for x in files):
        raise ValueError("safetensors weights required")
    actual = {}
    for p in root.rglob("*"):
        if p.is_symlink():
            raise ValueError("symlink prohibited in materialized snapshot")
        if p.is_file():
            name = p.relative_to(root).as_posix()
            if p.suffix.lower() in {".py", ".pyc", ".bin", ".pt", ".pth", ".pkl", ".pickle"}:
                raise ValueError("executable or pickle artifact prohibited")
            actual[name] = sha256(p)
    if actual != files:
        raise ValueError("snapshot missing, unexpected or changed files")
    return hashlib.sha256(json.dumps(manifest, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def run(root, manifest, output, device, max_tokens):
    if not 1 <= max_tokens <= 128:
        raise ValueError("max_tokens must be in 1..128")
    identity = verify_snapshot(root, manifest)
    output = Path(output)
    if output.exists():
        raise ValueError("refusing to overwrite prior result")
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["TRANSFORMERS_OFFLINE"] = "1"
    import torch
    import transformers
    from transformers import AutoModelForCausalLM, AutoTokenizer
    if device == "cuda" and not torch.cuda.is_available():
        raise RuntimeError("CUDA unavailable")
    torch.manual_seed(20261129)
    torch.set_num_threads(1)
    tokenizer = AutoTokenizer.from_pretrained(str(root), local_files_only=True, trust_remote_code=False)
    model = AutoModelForCausalLM.from_pretrained(
        str(root), local_files_only=True, trust_remote_code=False,
        use_safetensors=True, dtype=torch.bfloat16, low_cpu_mem_usage=True,
    ).to(device).eval()
    cases = read_rows(ROOT / "cases.jsonl")
    predictions = []
    if device == "cuda":
        torch.cuda.reset_peak_memory_stats()
    for case in cases:
        messages = [{"role": "user", "content": PROMPT_PREFIX + case["prompt"]}]
        kwargs = {"tokenize": False, "add_generation_prompt": True}
        if manifest["model_id"].startswith("Qwen/"):
            kwargs["enable_thinking"] = False
        text = tokenizer.apply_chat_template(messages, **kwargs)
        inputs = tokenizer(text, return_tensors="pt").to(device)
        if device == "cuda":
            torch.cuda.synchronize()
        start = time.perf_counter()
        with torch.inference_mode():
            generated = model.generate(**inputs, max_new_tokens=max_tokens, do_sample=False,
                                       pad_token_id=tokenizer.eos_token_id)
        if device == "cuda":
            torch.cuda.synchronize()
        response = generated[0, inputs["input_ids"].shape[1]:]
        predictions.append({"id": case["id"], "answer": tokenizer.decode(response, skip_special_tokens=True),
                            "seconds": round(time.perf_counter() - start, 6), "generated_tokens": len(response)})
    result = {"scope": "public synthetic development baseline, not production qualification",
              "model": manifest["model_id"], "revision": manifest["revision"], "snapshot_manifest_sha256": identity,
              "benchmark_sha256": sha256(ROOT / "cases.jsonl"), "runner_sha256": sha256(__file__),
              "torch": str(torch.__version__), "transformers": transformers.__version__,
              "device": device, "dtype": "bfloat16", "seed": 20261129, "max_new_tokens": max_tokens, "do_sample": False,
              "prompt_prefix": PROMPT_PREFIX, "score": score(cases, predictions), "predictions": predictions,
              "peak_process_rss_kib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
              "peak_cuda_allocated_bytes": torch.cuda.max_memory_allocated() if device == "cuda" else None}
    with output.open("x") as f:
        json.dump(result, f, indent=2)
    return result["score"]


def main():
    p = argparse.ArgumentParser()
    p.add_argument("snapshot", type=Path)
    p.add_argument("manifest", type=Path)
    p.add_argument("--verify-only", action="store_true")
    p.add_argument("--output", type=Path)
    p.add_argument("--device", choices=["cpu", "cuda"], default="cpu")
    p.add_argument("--max-tokens", type=int, default=24)
    a = p.parse_args()
    m = json.loads(a.manifest.read_text())
    if a.verify_only:
        print(verify_snapshot(a.snapshot, m))
    elif a.output is None:
        p.error("--output is required for inference")
    else:
        print(json.dumps(run(a.snapshot, m, a.output, a.device, a.max_tokens), indent=2))


if __name__ == "__main__":
    main()
