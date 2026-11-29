"""Measure local tokenizer coverage without model inference or language scoring."""
import argparse
import json
import os
from collections import defaultdict
from pathlib import Path
import unicodedata
from baseline import verify_snapshot, sha256


def audit(rows, encode, decode, unk_id=None):
    by_language = defaultdict(lambda: {"samples": 0, "words": 0, "characters": 0,
                                       "tokens": 0, "unknown_tokens": 0, "exact_roundtrips": 0})
    ids = set()
    for row in rows:
        if row["id"] in ids:
            raise ValueError("duplicate sample")
        ids.add(row["id"])
        text = unicodedata.normalize("NFC", row["text"])
        if not text.strip() or not row["language"]:
            raise ValueError("empty sample")
        tokens = encode(text)
        if not tokens:
            raise ValueError("tokenizer returned no tokens")
        stat = by_language[row["language"]]
        stat["samples"] += 1
        stat["words"] += len(text.split())
        stat["characters"] += len(text)
        stat["tokens"] += len(tokens)
        stat["unknown_tokens"] += sum(t == unk_id for t in tokens) if unk_id is not None else 0
        stat["exact_roundtrips"] += decode(tokens) == text
    if not ids:
        raise ValueError("empty sample set")
    for stat in by_language.values():
        stat["tokens_per_word"] = round(stat["tokens"] / stat["words"], 4)
        stat["tokens_per_character"] = round(stat["tokens"] / stat["characters"], 4)
    return dict(sorted(by_language.items()))


def main():
    p = argparse.ArgumentParser()
    p.add_argument("snapshot", type=Path)
    p.add_argument("manifest", type=Path)
    p.add_argument("samples", type=Path)
    p.add_argument("--output", type=Path, required=True)
    a = p.parse_args()
    manifest = json.loads(a.manifest.read_text())
    identity = verify_snapshot(a.snapshot, manifest)
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["TRANSFORMERS_OFFLINE"] = "1"
    import transformers
    from transformers import AutoTokenizer
    tokenizer = AutoTokenizer.from_pretrained(str(a.snapshot), local_files_only=True, trust_remote_code=False)
    rows = [json.loads(line) for line in a.samples.read_text().splitlines() if line.strip()]
    result = {"scope": "tokenization only; not translation or language comprehension",
              "snapshot_manifest_sha256": identity, "samples_sha256": sha256(a.samples),
              "transformers": transformers.__version__,
              "languages": audit(rows, lambda s: tokenizer.encode(s, add_special_tokens=False),
                                 lambda t: tokenizer.decode(t, clean_up_tokenization_spaces=False),
                                 tokenizer.unk_token_id)}
    with a.output.open("x") as f:
        json.dump(result, f, indent=2)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
