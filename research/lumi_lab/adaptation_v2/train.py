"""Pre-registered multitask adaptation with public capability regression tests."""
import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import random
import resource
import sys
import time

from dataset import build, canonical_hash

LAB = Path(__file__).resolve().parents[1] / "v1"
sys.path.insert(0, str(LAB))
from baseline import PROMPT_PREFIX, verify_snapshot
from bench import read_rows, score

SEEDS = (20261201, 20261202)


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("snapshot", type=Path)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--seed", type=int, choices=SEEDS, required=True)
    args = parser.parse_args()
    manifest = json.loads(args.manifest.read_text())
    if (manifest["model_id"], manifest["revision"]) != (
        "Qwen/Qwen3-0.6B", "c1899de289a04d12100db370d81485cdf75e47ca"
    ):
        raise ValueError("only reviewed pinned model allowed")
    if args.snapshot.is_symlink() or args.output.exists():
        raise ValueError("refuse unsafe snapshot or overwrite")
    identity = verify_snapshot(args.snapshot, manifest)
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["TRANSFORMERS_OFFLINE"] = "1"
    import torch
    import transformers
    import peft
    from transformers import AutoModelForCausalLM, AutoTokenizer
    from peft import LoraConfig, get_peft_model

    torch.manual_seed(args.seed)
    torch.set_num_threads(2)
    rng = random.Random(args.seed)
    data = build()
    regression = read_rows(LAB / "cases.jsonl")
    if set(r["prompt"] for r in regression) & {
        r["prompt"] for rows in data.values() for r in rows
    }:
        raise ValueError("regression prompt overlap")
    tokenizer = AutoTokenizer.from_pretrained(
        str(args.snapshot), local_files_only=True, trust_remote_code=False
    )
    base = AutoModelForCausalLM.from_pretrained(
        str(args.snapshot), local_files_only=True, trust_remote_code=False,
        use_safetensors=True, dtype=torch.float32, low_cpu_mem_usage=True,
    )

    def prompt_ids(row, legacy=False):
        rendered = tokenizer.apply_chat_template(
            [{"role": "user", "content": PROMPT_PREFIX + row["prompt"]}],
            tokenize=False, add_generation_prompt=True, enable_thinking=False,
        )
        # Match the historical public baseline's tokenization on the regression set.
        return tokenizer(rendered, add_special_tokens=legacy)["input_ids"]

    def sample(row):
        prompt = prompt_ids(row)
        answer = tokenizer(row["expected"], add_special_tokens=False)["input_ids"]
        answer += [tokenizer.eos_token_id]
        tokens = prompt + answer
        if len(tokens) > 256:
            raise ValueError("sequence budget exceeded")
        return {
            "input_ids": torch.tensor([tokens]),
            "attention_mask": torch.ones((1, len(tokens)), dtype=torch.long),
            "labels": torch.tensor([[-100] * len(prompt) + answer]),
        }

    def evaluate(model, rows, legacy=False):
        model.eval()
        predictions = []
        with torch.inference_mode():
            for row in rows:
                ids = torch.tensor([prompt_ids(row, legacy)])
                t = time.perf_counter()
                generated = model.generate(
                    input_ids=ids, attention_mask=torch.ones_like(ids),
                    max_new_tokens=24, do_sample=False, use_cache=True,
                    pad_token_id=tokenizer.eos_token_id,
                )
                answer = tokenizer.decode(generated[0, ids.shape[1]:], skip_special_tokens=True)
                predictions.append({"id": row["id"], "answer": answer,
                                    "seconds": time.perf_counter() - t})
        return {"score": score(rows, predictions), "predictions": predictions}

    def loss_on(model, rows):
        model.eval()
        with torch.inference_mode():
            loss = sum(float(model(**sample(row)).loss) for row in rows) / len(rows)
        if not math.isfinite(loss):
            raise ValueError("nonfinite validation loss")
        return loss

    started = time.monotonic()
    before = evaluate(base, data["test"])
    reg_before = evaluate(base, regression, True)
    val_before = loss_on(base, data["validation"])
    print("PRE", before["score"], reg_before["score"], flush=True)
    model = get_peft_model(base, LoraConfig(
        r=8, lora_alpha=16, target_modules=["q_proj", "v_proj"],
        lora_dropout=0.0, bias="none", task_type="CAUSAL_LM",
    ))
    params = [p for p in model.parameters() if p.requires_grad]
    if not params:
        raise RuntimeError("no trainable parameters")
    initial = [p.detach().clone() for p in params]
    optimizer = torch.optim.AdamW(params, lr=0.0003)
    model.config.use_cache = False
    losses = []
    model.train()
    for _epoch in range(2):
        order = list(data["train"])
        rng.shuffle(order)
        for row in order:
            if time.monotonic() - started > 900:
                raise RuntimeError("training time limit exceeded")
            optimizer.zero_grad(set_to_none=True)
            loss = model(**sample(row)).loss
            if not torch.isfinite(loss):
                raise ValueError("nonfinite training loss")
            loss.backward()
            torch.nn.utils.clip_grad_norm_(params, 1.0)
            optimizer.step()
            losses.append(float(loss.detach()))
            if len(losses) % 12 == 0:
                print("STEP", len(losses), losses[-1], flush=True)
    changed = sum(not torch.equal(p.detach(), initial[i]) for i, p in enumerate(params))
    if not changed:
        raise RuntimeError("no adapter updates")
    val_after = loss_on(model, data["validation"])
    after = evaluate(model, data["test"])
    reg_after = evaluate(model, regression, True)
    # A regression check must detect lost correct answers, not just equal totals.
    pre = {p["id"]: p["answer"].strip().casefold() for p in reg_before["predictions"]}
    post = {p["id"]: p["answer"].strip().casefold() for p in reg_after["predictions"]}
    lost = [r["id"] for r in regression if pre[r["id"]] == r["expected"].strip().casefold()
            and post[r["id"]] != r["expected"].strip().casefold()]
    gained = [r["id"] for r in regression if pre[r["id"]] != r["expected"].strip().casefold()
              and post[r["id"]] == r["expected"].strip().casefold()]
    adapter = args.output.parent / "ephemeral-adapter"
    model.save_pretrained(str(adapter), safe_serialization=True)
    result = {
        "experiment": "LUMI-ADAPT-002",
        "scope": "public synthetic multitask research, not real-world safety or production qualification",
        "model": manifest["model_id"], "revision": manifest["revision"],
        "snapshot_manifest_sha256": identity, "dataset_sha256": canonical_hash(data),
        "split_hashes": {name: canonical_hash(rows) for name, rows in data.items()},
        "split_counts": {name: len(rows) for name, rows in data.items()},
        "regression_benchmark_sha256": sha(LAB / "cases.jsonl"),
        "seed": args.seed, "method": "LoRA", "rank": 8, "alpha": 16,
        "steps": len(losses), "learning_rate": 0.0003, "device": "cpu", "dtype": "float32",
        "max_new_tokens": 24, "trainable_parameters": sum(p.numel() for p in params),
        "changed_adapter_tensors": changed, "losses": losses,
        "validation_loss_before": val_before, "validation_loss_after": val_after,
        "test_before": before, "test_after": after,
        "regression_before": reg_before, "regression_after": reg_after,
        "regression_lost_correct_ids": lost, "regression_gained_correct_ids": gained,
        "adapter_sha256": sha(adapter / "adapter_model.safetensors"), "adapter_retained": False,
        "torch": str(torch.__version__), "transformers": transformers.__version__,
        "peft": peft.__version__, "runner_sha256": sha(__file__),
        "dataset_builder_sha256": sha(Path(__file__).with_name("dataset.py")),
        "elapsed_seconds": time.monotonic() - started,
        "peak_rss_kib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
    }
    with args.output.open("x") as handle:
        json.dump(result, handle, indent=2)
    print("POST", after["score"], reg_after["score"], "lost", lost, "gained", gained, flush=True)


if __name__ == "__main__":
    main()
