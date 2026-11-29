"""Tokenization configuration for reproducible training plans (P1-C).

Pure data + deterministic statistics. No tokenizer is built or executed:
Lightworld's research direction records tokenization COVERAGE for the
languages it intends to serve (English and Ghanaian languages: Twi, Ewe, Ga,
Dagbani, Hausa...), because vocabulary coverage determines both quality and
sequence-length budgets. This module computes deterministic script-coverage
statistics for reference text so plans can be compared reproducibly.
"""
from __future__ import annotations

import hashlib
import unicodedata
from dataclasses import dataclass, field

SPECIAL_TOKENS_DEFAULT = (
    "<|begin_of_text|>",
    "<|end_of_text|>",
    "<|user|>",
    "<|assistant|>",
    "<|system|>",
    "<|eot|>",
)

# Scripts relevant to Ghanaian text: Latin (English/Twi/Ewe/Ga/Dagbani),
# Arabic (Hausa Ajami), and Adinkra/Nkyerewse symbols appear in corpora.
_SCRIPT_RANGES = {
    "latin": range(0x0041, 0x0250),
    "arabic": range(0x0600, 0x0700),
}


@dataclass(frozen=True)
class TokenizerConfig:
    """Tokenizer configuration recorded on a training plan."""

    tokenizer_id: str
    vocab_size: int
    max_sequence_length: int
    special_tokens: tuple[str, ...] = SPECIAL_TOKENS_DEFAULT
    target_languages: tuple[str, ...] = ("en", "tw", "ee", "ga", "dag")
    notes: str = ""
    vocab_coverage: dict[str, float] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.vocab_size < 256:
            raise ValueError(f"vocab_size too small: {self.vocab_size}")
        if self.max_sequence_length < 64:
            raise ValueError(f"max_sequence_length too small: {self.max_sequence_length}")
        if len(set(self.special_tokens)) != len(self.special_tokens):
            raise ValueError("duplicate special tokens")
        if len(self.target_languages) == 0:
            raise ValueError("at least one target language must be declared")

    @property
    def special_token_count(self) -> int:
        return len(self.special_tokens)

    def config_hash(self) -> str:
        """Deterministic hash of the tokenizer configuration."""
        canonical = "|".join(
            [
                self.tokenizer_id,
                str(self.vocab_size),
                str(self.max_sequence_length),
                ",".join(sorted(self.special_tokens)),
                ",".join(sorted(self.target_languages)),
            ]
        )
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def script_coverage(reference_text: str) -> dict[str, float]:
    """Deterministic script-coverage statistics for reference text.

    Returns the fraction of code points per script (latin, arabic) and
    'other'. Purely statistical: it makes no claims about language identity.
    """
    counts = {"latin": 0, "arabic": 0, "other": 0}
    total = 0
    for ch in unicodedata.normalize("NFC", reference_text):
        if ch.isalpha():
            total += 1
            codepoint = ord(ch)
            if codepoint in _SCRIPT_RANGES["latin"]:
                counts["latin"] += 1
            elif codepoint in _SCRIPT_RANGES["arabic"]:
                counts["arabic"] += 1
            else:
                counts["other"] += 1
    if total == 0:
        return {k: 0.0 for k in counts}
    return {k: round(v / total, 4) for k, v in counts.items()}
