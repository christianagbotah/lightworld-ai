"""Independent evidence check for LUMI-ADAPT-001; no ML dependency."""
import hashlib
import importlib.util
import json
import math
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
EVIDENCE = ROOT / "docs/research/evidence/LUMI-ADAPT-001"


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def canonical(value):
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def require(condition, description):
    if not condition:
        raise ValueError(description)


def verify(root=EVIDENCE):
    result = json.loads((root / "result.json").read_text())
    snapshot = json.loads((root / "snapshot.json").read_text())
    dataset = json.loads((root / "dataset.json").read_text())
    require(result["experiment"] == "LUMI-ADAPT-001", "wrong experiment")
    require(snapshot["model_id"] == result["model"] == "Qwen/Qwen3-0.6B", "wrong model")
    require(snapshot["revision"] == result["revision"], "revision mismatch")
    require(snapshot["license"] == "Apache-2.0", "unexpected license")
    require(canonical(snapshot) == result["snapshot_manifest_sha256"], "snapshot mismatch")
    require(digest(root / "runner.py") == result["runner_sha256"], "runner mismatch")
    require(canonical(dataset) == result["dataset_sha256"], "dataset mismatch")
    require(set(dataset) == {"train", "validation", "test"}, "unexpected split")
    require({k: len(v) for k, v in dataset.items()} == result["split_counts"], "counts mismatch")
    require(result["split_counts"] == {"train": 36, "validation": 12, "test": 18}, "wrong counts")
    require({k: canonical(v) for k, v in dataset.items()} == result["split_hashes"], "split mismatch")
    rows = [r for split in dataset.values() for r in split]
    require(len({r["id"] for r in rows}) == len(rows), "duplicate ID")
    require(len({r["prompt"] for r in rows}) == len(rows), "duplicate prompt")
    # Execute only the known checked-in synthetic generator, not a caller-supplied script.
    builder_path = ROOT / "research/lumi_lab/adaptation_v1/dataset.py"
    require(digest(root / "dataset_builder.py") == digest(builder_path), "builder mismatch")
    spec = importlib.util.spec_from_file_location("lumi_synthetic_dataset", builder_path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    require(module.build() == dataset, "dataset does not reproduce")
    expected = {r["id"]: r["answer"] for r in dataset["test"]}
    scores = []
    for key in ("test_before", "test_after"):
        report = result[key]
        predictions = report["predictions"]
        ids = [p["id"] for p in predictions]
        require(len(ids) == len(set(ids)) == len(expected), "prediction count or duplicate mismatch")
        require(set(ids) == set(expected), "prediction IDs mismatch")
        require(all(p["expected"] == expected[p["id"]] for p in predictions), "answer key mismatch")
        count = sum(p["answer"].strip() == expected[p["id"]] for p in predictions)
        require(count == report["correct"] and report["total"] == len(expected), "score mismatch")
        scores.append(count)
    require(result["steps"] == len(result["losses"]) == 72, "step count mismatch")
    require(all(math.isfinite(x) and x >= 0 for x in result["losses"]), "invalid loss")
    require(result["method"] == "LoRA" and result["changed_adapter_tensors"] > 0, "no LoRA update")
    require(result["adapter_retained"] is False, "unexpected adapter retention")
    return {"before": scores[0], "after": scores[1], "total": len(expected),
            "result_sha256": digest(root / "result.json"),
            "dataset_sha256": result["dataset_sha256"],
            "scope": "synthetic experiment evidence only, not model qualification"}


if __name__ == "__main__":
    print(json.dumps(verify(), indent=2))
