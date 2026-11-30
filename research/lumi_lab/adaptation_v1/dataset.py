"""Original synthetic task. No external corpus or Ghana factual claims."""
import hashlib
import json

LABELS = {"paid": "LUMI_CLEAR", "pending": "LUMI_WAIT", "cancelled": "LUMI_VOID"}


def build():
    result = {}
    for split, count, start in (("train", 36, 100), ("validation", 12, 300), ("test", 18, 700)):
        rows = []
        for i in range(count):
            status = list(LABELS)[i % 3]
            ref = start + i
            amount = 19 + ref * 3
            if split == "train":
                prompt = (
                    f"Synthetic ledger: entry T{ref}; amount {amount}; status {status}. "
                    "Return the Lumi ledger code only."
                )
            elif split == "validation":
                prompt = (
                    f"Classify demo invoice V{ref}, marked {status}, with a total of {amount}. "
                    "Provide only its Lumi ledger code."
                )
            else:
                prompt = (
                    f"Demo receipt H{ref}: payment state={status}; value={amount}. "
                    "Which Lumi ledger code applies? Code only."
                )
            rows.append({"id": f"{split}-{ref}", "prompt": prompt, "answer": LABELS[status]})
        result[split] = rows
    return result


def canonical_hash(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


if __name__ == "__main__":
    print(json.dumps(build(), indent=2))
