"""Frozen tokenizer-identity probe set (DIRECTIVE 011 Task 2).

The optimized runtime must tokenize these EXACT strings to the SAME
token ids as the reference tokenizer before any measurement is honest.
The strings cover: English, Twi, Ewe, Ga, Fante, Dagbani, numerals,
code, and punctuation edge cases.
"""
from __future__ import annotations

import json
from pathlib import Path

PROBE_SET: tuple[str, ...] = (
    "Lightworld AI serves Ghanaian enterprises.",
    "Akwaaba! Medaase wo mmoa no.",
    "Miawoe zɔ, woenɛ agoo.",
    "Ga ha ji, wɔjɔmɔ yɛ shika.",
    "Mema mo akye, yɛfrɛ me Kwaku.",
    "A yi ya yili, ka di kpe.</s>",
    "def total(tax_rate_bps: int) -> Decimal:\n    return round(tax, 2)",
    "INV-202611-00001 | GHS 199.00 | VAT 0.00",
    "ṣọmọ 12345 ñ õ € £ ₵ 0.005 -42",
)


def probe_sha256() -> str:
    """Stable identity of the probe set (recorded with every result)."""
    blob = "\n".join(PROBE_SET).encode("utf-8")
    import hashlib

    return hashlib.sha256(blob).hexdigest()


def load_reference_ids(path: Path) -> dict[str, list[int]]:
    """Reference tokenizer ids recorded by the operator/runner."""
    data = json.loads(path.read_text(encoding="utf-8"))
    ids = data.get("reference_token_ids")
    if not isinstance(ids, dict) or set(ids) != set(PROBE_SET):
        raise ValueError(
            "reference tokenizer ids must cover the exact probe set"
        )
    return ids


def verify_tokenizer_identity(
    reference_ids: dict[str, list[int]],
    runtime_ids: dict[str, list[int]],
) -> bool:
    """Exact token-id equality across the whole probe set."""
    if set(runtime_ids) != set(PROBE_SET):
        return False
    return all(runtime_ids[key] == reference_ids[key] for key in PROBE_SET)
