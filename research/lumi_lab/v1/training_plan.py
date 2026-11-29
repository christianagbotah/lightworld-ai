"""Generate a bounded LoRA/QLoRA experiment plan. Does not execute training."""
import argparse
import json
import re
from pathlib import Path
from data_prepare import canonical_hash

MODELS = {"Qwen/Qwen3-4B": 4_000_000_000, "Qwen/Qwen3-8B": 8_000_000_000,
          "HuggingFaceTB/SmolLM2-135M-Instruct": 135_000_000}


def plan(model, dataset, baseline, config):
    if model.get("model_id") not in MODELS or model.get("license") != "Apache-2.0":
        raise ValueError("unsupported text model or license")
    if not re.fullmatch("[0-9a-f]{40}", model.get("revision", "")):
        raise ValueError("immutable model revision required")
    for key in ("snapshot_manifest_sha256",):
        if not re.fullmatch("[0-9a-f]{64}", model.get(key, "")):
            raise ValueError("invalid model digest")
    if baseline.get("model") != model["model_id"] or baseline.get("revision") != model["revision"] or baseline.get("snapshot_manifest_sha256") != model["snapshot_manifest_sha256"]:
        raise ValueError("baseline must match exact model snapshot")
    if not re.fullmatch("[0-9a-f]{64}", baseline.get("benchmark_sha256", "")):
        raise ValueError("invalid benchmark digest")
    if dataset.get("scope") != "synthetic engineering only" or dataset.get("commercial_release_eligible") is not False:
        raise ValueError("only synthetic engineering plans supported")
    for key in ("dataset_sha256", "rights_registry_sha256"):
        if not re.fullmatch("[0-9a-f]{64}", dataset.get(key, "")):
            raise ValueError("invalid dataset digest")
    if not all(dataset.get("split_counts", {}).get(s, 0) > 0 for s in ("train", "validation", "test")):
        raise ValueError("missing dataset split")
    method = config.get("method")
    if method not in {"lora", "qlora"}:
        raise ValueError("unsupported adaptation method")
    for key, lo, hi in (("rank", 4, 64), ("max_steps", 1, 1000), ("max_length", 64, 2048),
                        ("micro_batch", 1, 4), ("gradient_accumulation", 1, 32), ("seed", 0, 2**32-1)):
        value = config.get(key)
        if type(value) is not int or not lo <= value <= hi:
            raise ValueError("configuration out of bounds: " + key)
    if not 0 < config.get("learning_rate", 0) <= 0.001:
        raise ValueError("learning rate out of bounds")
    if config.get("paid_compute_authorized") is not False:
        raise ValueError("this planner grants no spending authority")
    bits = 4 if method == "qlora" else 16
    result = {"schema": 1, "status": "planned_not_executed", "model": model,
              "dataset": dataset, "baseline_sha256": canonical_hash(baseline),
              "benchmark_sha256": baseline["benchmark_sha256"], "config": config,
              "nominal_base_weight_bytes": MODELS[model["model_id"]] * bits // 8,
              "memory_warning": "lower bound only; excludes activations, quantization metadata, optimizer, cache and runtime",
              "training_authorized": False, "commercial_release_eligible": False}
    result["plan_sha256"] = canonical_hash(result)
    return result


def main():
    p = argparse.ArgumentParser()
    for name in ("model", "dataset", "baseline", "config", "output"):
        p.add_argument(name, type=Path)
    a = p.parse_args()
    result = plan(*(json.loads(x.read_text()) for x in (a.model, a.dataset, a.baseline, a.config)))
    with a.output.open("x") as f:
        json.dump(result, f, indent=2)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
