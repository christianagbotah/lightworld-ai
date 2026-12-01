"""Recompute multitask adaptation results, without importing an ML runtime.

Evidence consistency is not independent model execution or qualification.
Never execute code from a downloaded evidence directory.
"""
import argparse
import hashlib
import importlib.util
import json
import math
from pathlib import Path
import re

from bench import read_rows, score

LAB = Path(__file__).resolve().parent
RUNNER = LAB.parent / "adaptation_v2" / "train.py"
BUILDER = RUNNER.with_name("dataset.py")
SEEDS = (20261201, 20261202)
REVISION = "c1899de289a04d12100db370d81485cdf75e47ca"
SNAPSHOT_SHA = "5c2accd1e691af14498db00c9625f07aedaf8df97bd3048ae94eb281d25c2278"
DATASET_SHA = "beb8b37869113fa7c576dca807e3c17ec96e2f1e463571c412434e13a44ff598"
REGRESSION_SHA = "3bacb0d478f31d2fd46fb6021ee91f054ff54acc83689fc04f5ad07a037dd505"


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def canonical(value):
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def require(ok, message):
    if not ok:
        raise ValueError(message)


def finite_nonnegative(value):
    return type(value) in (int, float) and math.isfinite(value) and value >= 0


def correct_ids(cases, predictions):
    expected = {r["id"]: r["expected"].strip().casefold() for r in cases}
    require(len(predictions) == len(expected), "prediction count mismatch")
    require({p["id"] for p in predictions} == set(expected), "prediction IDs mismatch")
    require(all(finite_nonnegative(p["seconds"]) for p in predictions), "invalid timing")
    return {p["id"] for p in predictions
            if p["answer"].strip().casefold() == expected[p["id"]]}


def verify_one(root, seed):
    r = json.loads((root / "result.json").read_text())
    data = json.loads((root / "dataset.json").read_text())
    snapshot = json.loads((root / "snapshot.json").read_text())
    require(r["experiment"] == "LUMI-ADAPT-002" and r["seed"] == seed, "experiment identity")
    require(r["model"] == snapshot["model_id"] == "Qwen/Qwen3-0.6B", "model identity")
    require(r["revision"] == snapshot["revision"] == REVISION, "revision identity")
    require(snapshot["license"] == "Apache-2.0", "license identity")
    require(canonical(snapshot) == r["snapshot_manifest_sha256"] == SNAPSHOT_SHA,
            "snapshot digest")
    require(snapshot["files"].get("model.safetensors") ==
            "f47f71177f32bcd101b7573ec9171e6a57f4f4d31148d38e382306f42996874b",
            "pinned weight digest")
    require(sha(RUNNER) == r["runner_sha256"], "runner digest")
    require(sha(BUILDER) == r["dataset_builder_sha256"], "builder digest")
    require(canonical(data) == r["dataset_sha256"] == DATASET_SHA, "dataset digest")
    require({k: canonical(v) for k, v in data.items()} == r["split_hashes"], "split digest")
    require({k: len(v) for k, v in data.items()} == r["split_counts"] ==
            {"train": 48, "validation": 16, "test": 24}, "split counts")
    require(sha(LAB / "cases.jsonl") == r["regression_benchmark_sha256"] ==
            REGRESSION_SHA, "regression digest")
    require(r["method"] == "LoRA" and r["rank"] == 8 and r["alpha"] == 16
            and r["learning_rate"] == 0.0003 and r["device"] == "cpu"
            and r["dtype"] == "float32" and r["max_new_tokens"] == 24, "training protocol")
    require(r["steps"] == len(r["losses"]) == 96
            and all(finite_nonnegative(x) for x in r["losses"]), "loss evidence")
    require(r["changed_adapter_tensors"] > 0 and r["trainable_parameters"] > 0
            and r["adapter_retained"] is False
            and bool(re.fullmatch("[0-9a-f]{64}", r["adapter_sha256"])), "adapter evidence")
    require(all(finite_nonnegative(r[k]) for k in (
        "validation_loss_before", "validation_loss_after", "elapsed_seconds", "peak_rss_kib"
    )), "runtime evidence")
    spec = importlib.util.spec_from_file_location("lumi_adapt002_builder", BUILDER)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    require(module.build() == data, "dataset reproducibility")
    regression = read_rows(LAB / "cases.jsonl")
    counts = {}
    ids = {}
    for key, cases in (
        ("test_before", data["test"]), ("test_after", data["test"]),
        ("regression_before", regression), ("regression_after", regression),
    ):
        report = r[key]
        ids[key] = correct_ids(cases, report["predictions"])
        computed = score(cases, report["predictions"])
        require(computed == report["score"], f"score mismatch: {key}")
        counts[key] = computed
    lost = ids["regression_before"] - ids["regression_after"]
    gained = ids["regression_after"] - ids["regression_before"]
    require(sorted(lost) == sorted(r["regression_lost_correct_ids"]), "lost IDs mismatch")
    require(sorted(gained) == sorted(r["regression_gained_correct_ids"]), "gained IDs mismatch")
    favorable = (
        counts["test_after"]["correct"] > counts["test_before"]["correct"]
        and r["validation_loss_after"] < r["validation_loss_before"]
        and counts["regression_after"]["correct"] >= counts["regression_before"]["correct"]
        and not lost
    )
    return {"seed": seed, "scores": counts, "lost": sorted(lost), "gained": sorted(gained),
            "validation_loss_before": r["validation_loss_before"],
            "validation_loss_after": r["validation_loss_after"],
            "changed_adapter_tensors": r["changed_adapter_tensors"],
            "elapsed_seconds": r["elapsed_seconds"], "result_sha256": sha(root / "result.json"),
            "favorable_signal": favorable}


def verify(root):
    runs = [verify_one(root / str(seed), seed) for seed in SEEDS]
    return {"experiment": "LUMI-ADAPT-002", "runs": runs,
            "preregistered_signal_passed": all(r["favorable_signal"] for r in runs),
            "qualification_granted": False,
            "scope": "public synthetic evidence consistency only; no production or safety qualification"}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("root", type=Path, help="directory containing both seed result directories")
    args = parser.parse_args()
    print(json.dumps(verify(args.root), indent=2))
