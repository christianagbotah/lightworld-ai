"""Original synthetic development corpus. No scraped or third-party text."""
from __future__ import annotations

import hashlib
import json
import random
from pathlib import Path

SEED = 20261202
COLORS = ("red", "blue", "green", "gold", "white", "black")
SHAPES = ("circle", "square", "star", "triangle")
ZONES = ("north", "south", "east", "west")
FIELDS = ("color", "shape", "zone")


def build() -> dict:
    rng = random.Random(SEED)
    groups = list(range(240))
    rng.shuffle(groups)
    result = {"format": "lumi-native-synthetic-v1", "seed": SEED,
              "rights": "original synthetic text authored for Lightworld research",
              "contains_real_personal_data": False, "splits": {}}
    for name, ids in (("train", groups[:192]), ("validation", groups[192:216]),
                      ("test", groups[216:])):
        rows = []
        for gid in ids:
            facts = dict(zip(FIELDS, (rng.choice(COLORS), rng.choice(SHAPES),
                                     rng.choice(ZONES)), strict=True))
            # Each held-out group has a new synthetic entity and facts.
            order = list(FIELDS)
            rng.shuffle(order)
            record = " ".join(f"{key}={facts[key]}" for key in order)
            for field in FIELDS:
                prompt = f"Record {gid:03d}: {record}.\nQuestion: {field}?\nAnswer:"
                rows.append({"id": f"{gid:03d}-{field}", "group": gid,
                             "prompt": prompt, "answer": " " + facts[field]})
        result["splits"][name] = rows
    validate(result)
    return result


def validate(data: dict) -> None:
    groups, ids, prompts = set(), set(), set()
    for split, n in (("train", 576), ("validation", 72), ("test", 72)):
        rows = data["splits"][split]
        if len(rows) != n:
            raise ValueError("incorrect split count")
        local_groups = set()
        for row in rows:
            if row["id"] in ids or row["prompt"] in prompts or row["group"] in groups:
                raise ValueError("cross-split leakage or duplicate example")
            ids.add(row["id"])
            prompts.add(row["prompt"])
            local_groups.add(row["group"])
        if len(local_groups) != n // 3:
            raise ValueError("group cardinality mismatch")
        groups.update(local_groups)


def canonical(data: dict) -> bytes:
    return (json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
            + "\n").encode()


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


if __name__ == "__main__":
    print(canonical(build()).decode(), end="")
