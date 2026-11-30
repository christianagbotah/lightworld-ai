"""Bounded genuine pretrained LoRA experiment; synthetic format learning only."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import random
import resource
import sys
import time

from dataset import build, canonical_hash

LAB = Path(__file__).resolve().parents[1] / "v1"
sys.path.insert(0, str(LAB))
from baseline import verify_snapshot  # noqa: E402


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("snapshot", type=Path)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    manifest = json.loads(args.manifest.read_text())
    if manifest["model_id"] != "Qwen/Qwen3-0.6B":
        raise ValueError("only the reviewed 0.6B snapshot is allowed")
    identity = verify_snapshot(args.snapshot, manifest)
    if args.output.exists():
        raise ValueError("refuse overwrite")
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["TRANSFORMERS_OFFLINE"] = "1"
    import torch
    import transformers
    import peft
    from transformers import AutoModelForCausalLM, AutoTokenizer
    from peft import LoraConfig, get_peft_model

    seed = 20261130
    torch.manual_seed(seed)
    torch.set_num_threads(2)
    rng = random.Random(seed)
    data = build()
    assert len({r["prompt"] for rows in data.values() for r in rows}) == 66
    tokenizer = AutoTokenizer.from_pretrained(
        str(args.snapshot), local_files_only=True, trust_remote_code=False
    )
    base = AutoModelForCausalLM.from_pretrained(
        str(args.snapshot), local_files_only=True, trust_remote_code=False,
        use_safetensors=True, dtype=torch.float32, low_cpu_mem_usage=True,
    )

    def prompt_ids(row):
        text = tokenizer.apply_chat_template(
            [{"role": "user", "content": row["prompt"]}],
            tokenize=False, add_generation_prompt=True, enable_thinking=False,
        )
        return tokenizer(text, add_special_tokens=False)["input_ids"]

    def sample(row):
        prompt = prompt_ids(row)
        answer = tokenizer(row["answer"], add_special_tokens=False)["input_ids"]
        answer += [tokenizer.eos_token_id]
        tokens = prompt + answer
        if len(tokens) > 160:
            raise ValueError("sequence budget exceeded")
        return {
            "input_ids": torch.tensor([tokens]),
            "attention_mask": torch.ones((1, len(tokens)), dtype=torch.long),
            "labels": torch.tensor([[-100] * len(prompt) + answer]),
        }

    def evaluate(model, rows):
        model.eval()
        predictions = []
        with torch.inference_mode():
            for row in rows:
                ids = torch.tensor([prompt_ids(row)])
                generated = model.generate(
                    input_ids=ids, attention_mask=torch.ones_like(ids),
                    max_new_tokens=12, do_sample=False, use_cache=True,
                    pad_token_id=tokenizer.eos_token_id,
                )
                answer = tokenizer.decode(generated[0, ids.shape[1]:], skip_special_tokens=True)
                predictions.append({"id": row["id"], "expected": row["answer"], "answer": answer})
        return {
            "correct": sum(p["answer"].strip() == p["expected"] for p in predictions),
            "total": len(rows), "predictions": predictions,
        }

    def loss_on(model, rows):
        model.eval()
        with torch.inference_mode():
            return sum(float(model(**sample(row)).loss) for row in rows) / len(rows)

    started = time.monotonic()
    # Test set is measured once before and once after fixed training, never used for updates.
    baseline = evaluate(base, data["test"])
    baseline_val = loss_on(base, data["validation"])
    model = get_peft_model(base, LoraConfig(
        r=8, lora_alpha=16, target_modules=["q_proj", "v_proj"],
        lora_dropout=0.0, bias="none", task_type="CAUSAL_LM",
    ))
    params = [p for p in model.parameters() if p.requires_grad]
    if not params:
        raise RuntimeError("no trainable parameters")
    optimizer = torch.optim.AdamW(params, lr=0.0003)
    initial = [p.detach().clone() for p in params]
    losses = []
    model.config.use_cache = False
    model.train()
    for _epoch in range(2):
        order = list(data["train"])
        rng.shuffle(order)
        for row in order:
            if time.monotonic() - started > 900:
                raise RuntimeError("experiment time budget exceeded")
            optimizer.zero_grad(set_to_none=True)
            loss = model(**sample(row)).loss
            if not torch.isfinite(loss):
                raise RuntimeError("nonfinite training loss")
            loss.backward()
            torch.nn.utils.clip_grad_norm_(params, 1.0)
            optimizer.step()
            losses.append(float(loss.detach()))
            if len(losses) % 12 == 0:
                print(f"step={len(losses)} loss={losses[-1]:.6f}", flush=True)
    changed = sum(not torch.equal(p.detach(), initial[i]) for i, p in enumerate(params))
    if changed == 0:
        raise RuntimeError("no adapter tensors changed")
    post_val = loss_on(model, data["validation"])
    post = evaluate(model, data["test"])
    # Adapter stays in the ephemeral runner: only a digest and metrics are retained.
    adapter = args.output.parent / "ephemeral-adapter"
    model.save_pretrained(str(adapter), safe_serialization=True)
    digest = hashlib.sha256((adapter / "adapter_model.safetensors").read_bytes()).hexdigest()
    result = {
        "experiment": "LUMI-ADAPT-001",
        "scope": "original synthetic format-learning proof; not Ghana knowledge or production qualification",
        "model": manifest["model_id"], "revision": manifest["revision"],
        "snapshot_manifest_sha256": identity,
        "dataset_sha256": canonical_hash(data), "split_hashes": {
            name: canonical_hash(rows) for name, rows in data.items()
        },
        "split_counts": {name: len(rows) for name, rows in data.items()},
        "seed": seed, "method": "LoRA", "rank": 8, "alpha": 16,
        "steps": len(losses), "learning_rate": 0.0003, "device": "cpu",
        "dtype": "float32", "trainable_parameters": sum(p.numel() for p in params),
        "changed_adapter_tensors": changed, "losses": losses,
        "validation_loss_before": baseline_val, "validation_loss_after": post_val,
        "test_before": baseline, "test_after": post,
        "adapter_sha256": digest, "adapter_retained": False,
        "torch": str(torch.__version__), "transformers": transformers.__version__,
        "peft": peft.__version__, "runner_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "elapsed_seconds": round(time.monotonic() - started, 3),
        "peak_rss_kib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
    }
    with args.output.open("x") as handle:
        json.dump(result, handle, indent=2)
    print(json.dumps(result, indent=2), flush=True)


if __name__ == "__main__":
    main()
