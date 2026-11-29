"""Offline exact-match development smoke suite; no model inference."""
import argparse
from collections import defaultdict
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def read_rows(path):
    return [json.loads(line) for line in Path(path).read_text().splitlines() if line.strip()]


def index(rows):
    out = {}
    for row in rows:
        key = row["id"]
        if not isinstance(key, str) or not key or key in out:
            raise ValueError(f"invalid or duplicate case: {key}")
        out[key] = row
    return out


def validate(cases, sources):
    if not cases or not sources:
        raise ValueError("empty registry")
    index(cases)
    index(sources)
    for case in cases:
        for field in ("domain", "prompt", "expected"):
            if not isinstance(case.get(field), str) or not case[field].strip():
                raise ValueError(f"missing {field}")
    for source in sources:
        if source["status"] != "candidate" or source["approved_uses"] != []:
            raise ValueError("discovery registry must grant no use")
        if source["reviewer"] is not None or source["license_evidence"] is not None:
            raise ValueError("unexpected approval metadata")
        if not source["url"].startswith("https://"):
            raise ValueError("invalid URL")
    return {"cases": len(cases), "candidate_sources": len(sources),
            "approved_sources": 0,
            "benchmark_sha256": hashlib.sha256((ROOT / "cases.jsonl").read_bytes()).hexdigest()}


def score(cases, predictions):
    expected = index(cases)
    actual = index(predictions)
    if set(actual) - set(expected):
        raise ValueError("unexpected prediction ID")
    for row in actual.values():
        if not isinstance(row.get("answer"), str):
            raise ValueError("answer must be a string")
    domains = defaultdict(lambda: {"correct": 0, "total": 0})
    for key, case in expected.items():
        entry = domains[case["domain"]]
        entry["total"] += 1
        if key in actual and actual[key]["answer"].strip().casefold() == case["expected"].strip().casefold():
            entry["correct"] += 1
    return {"correct": sum(x["correct"] for x in domains.values()),
            "total": len(cases), "missing": len(expected) - len(actual),
            "by_domain": dict(sorted(domains.items()))}


def main():
    p = argparse.ArgumentParser()
    p.add_argument("command", choices=["validate", "prompts", "score", "self-test"])
    p.add_argument("predictions", nargs="?")
    args = p.parse_args()
    cases = read_rows(ROOT / "cases.jsonl")
    sources = json.loads((ROOT / "sources.json").read_text())
    info = validate(cases, sources)
    if args.command == "prompts":
        for case in cases:
            print(json.dumps({k: v for k, v in case.items() if k != "expected"}))
        return
    if args.command == "score":
        if not args.predictions:
            p.error("prediction file required")
        info.update(score(cases, read_rows(args.predictions)))
    elif args.command == "self-test":
        info.update(score(cases, [{"id": x["id"], "answer": x["expected"]} for x in cases]))
        info["mode"] = "scorer self-test, not inference"
    print(json.dumps(info, indent=2))


if __name__ == "__main__":
    main()
