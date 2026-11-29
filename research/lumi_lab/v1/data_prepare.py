"""Fail-closed offline dataset validation. Never downloads or approves sources."""
import argparse
import hashlib
import json
from pathlib import Path
import unicodedata

SPLITS = {"train", "validation", "test"}
LANGUAGES = {"en", "tw", "ee", "gaa", "fat", "dag", "other"}


def canonical_hash(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                                     separators=(",", ":")).encode()).hexdigest()


def normalize(text):
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split())


def prepare(rows, approvals, purpose="training"):
    if purpose != "training":
        raise ValueError("this pipeline is for training data preparation only")
    approved = {}
    for item in approvals:
        source = item["source_id"]
        if source in approved:
            raise ValueError("duplicate rights record")
        approved[source] = item
    ids, groups, prompts, contents = set(), {}, {}, {}
    counts = {s: 0 for s in sorted(SPLITS)}
    languages = {}
    ordered = []
    for row in rows:
        for field in ("id", "source_id", "group_id", "language", "split", "instruction", "response", "artifact_sha256"):
            if not isinstance(row.get(field), str) or not row[field].strip():
                raise ValueError("missing field: " + field)
        rid, split, group = row["id"], row["split"], row["group_id"]
        if rid in ids or split not in SPLITS or row["language"] not in LANGUAGES:
            raise ValueError("duplicate row or invalid split/language")
        ids.add(rid)
        source = approved.get(row["source_id"], {})
        # Metadata validation is not proof of legal permission. Trusted staff
        # must maintain the approval registry outside untrusted data imports.
        for field in ("reviewer", "license_reference", "review_evidence", "artifact_sha256"):
            if not isinstance(source.get(field), str) or not source[field].strip():
                raise ValueError("missing reviewed rights evidence: " + row["source_id"])
        if (source.get("status") != "approved" or source.get("commercial_training") is not True
                or source.get("privacy_reviewed") is not True or source.get("synthetic") is not True
                or "training" not in source.get("approved_uses", [])):
            raise ValueError("source not eligible for this synthetic-only preparation")
        if row["artifact_sha256"] != source["artifact_sha256"] or len(row["artifact_sha256"]) != 64 or any(c not in "0123456789abcdef" for c in row["artifact_sha256"]):
            raise ValueError("source artifact identity mismatch")
        if group in groups and groups[group] != split:
            raise ValueError("source group crosses evaluation boundary")
        groups[group] = split
        prompt = normalize(row["instruction"])
        answer = normalize(row["response"])
        if not prompt or not answer:
            raise ValueError("empty normalized example")
        if prompt in prompts and prompts[prompt] != split:
            raise ValueError("normalized instruction crosses evaluation boundary")
        prompts[prompt] = split
        fingerprint = canonical_hash([prompt, answer])
        if fingerprint in contents:
            raise ValueError("duplicate normalized example")
        contents[fingerprint] = rid
        counts[split] += 1
        languages[row["language"]] = languages.get(row["language"], 0) + 1
        ordered.append({k: row[k] for k in ("id", "source_id", "artifact_sha256", "group_id", "language", "split", "instruction", "response")})
    if not all(counts.values()):
        raise ValueError("train, validation and test must all be nonempty")
    ordered.sort(key=lambda r: r["id"])
    return {"schema": 1, "scope": "synthetic engineering only", "rows": len(ordered),
            "split_counts": counts, "language_counts": dict(sorted(languages.items())),
            "dataset_sha256": canonical_hash(ordered),
            "rights_registry_sha256": canonical_hash(sorted(approvals, key=lambda x: x["source_id"])),
            "commercial_release_eligible": False}


def load_jsonl(path):
    return [json.loads(line) for line in Path(path).read_text().splitlines() if line.strip()]


def main():
    p = argparse.ArgumentParser()
    p.add_argument("rows", type=Path)
    p.add_argument("rights", type=Path)
    p.add_argument("--output", type=Path, required=True)
    a = p.parse_args()
    result = prepare(load_jsonl(a.rows), json.loads(a.rights.read_text()))
    with a.output.open("x") as f:
        json.dump(result, f, indent=2)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
