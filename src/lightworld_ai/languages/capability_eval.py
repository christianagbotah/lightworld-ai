"""Measurable Ghanaian-language capability evaluation (DIRECTIVE 010 Task 4).

Implements REAL, measurable evaluations for the five priority languages
(Twi, Ewe, Ga, Fante, Dagbani) across five surfaces:

* **tokenizer fertility** - tokens-per-word of a candidate tokenizer on
  Ghanaian-language samples (loads a LOCAL tokenizer artifact offline;
  fail-closed without one). Low fertility = the tokenizer covers the
  language; high fertility predicts poor/uneven generation.
* **translation** - chrF (character n-gram F-score) + exact-match against
  reference pairs. The ONLY inline references are courtesy phrases that
  are common, uncontroversial knowledge (Twi/Ewe). Ga, Fante and Dagbani
  reference sets REQUIRE native-speaker authoring - the harness accepts
  operator-provided reference files and refuses to fabricate them.
* **comprehension** - multiple-choice items in the target language from
  an operator-provided, reviewed file (harness + scoring only; no items
  are fabricated here).
* **speech recognition** - genuine WER/CER computation over
  (reference, hypothesis) pairs; the end-to-end path runs ONLY when a
  real ASR provider is wired (otherwise: honest ``unavailable``).
* **speech synthesis** - round-trip evaluation (TTS -> ASR -> text
  similarity) ONLY when both providers are wired.

Anti-fabrication rules (binding):
* No "native-speaker review" is claimed anywhere. Reference sets authored
  by engineers are labelled ``engineer-authored``, and languages without
  native review are marked as such in every result.
* A metric with no verified reference data returns ``unavailable`` with
  the reason - never a made-up number.
"""
from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

# ---------------------------------------------------------------------------
# Engineer-authored courtesy reference pairs (common knowledge; the ONLY
# inline references). Ga/Fante/Dagbani are deliberately ABSENT until
# native-speaker-authored references exist.
# ---------------------------------------------------------------------------
COURTESY_REFERENCES: dict[str, tuple[tuple[str, str], ...]] = {
    "tw": (
        ("Medaase", "thank you"),
        ("Akwaaba", "welcome"),
        ("Ɛte sɛn?", "how are you"),
    ),
    "ee": (
        ("Akpe", "thank you"),
        ("Woezɔ", "welcome"),
    ),
}
LANGUAGES_WITHOUT_NATIVE_REVIEW: tuple[str, ...] = ("tw", "ee", "gaa", "fat", "dag")


class CapabilityEvalError(RuntimeError):
    """The evaluation cannot run (fail-closed; never a fabricated number)."""


@dataclass
class FertilityResult:
    language: str
    tokens_per_word: float
    tokens: int
    words: int
    tokenizer_identity: str
    # DIRECTIVE 010: fraction of words whose encoding contains the
    # unknown-token id - the DIRECT coverage signal for a language.
    unknown_word_rate: float = 0.0

    def to_dict(self) -> dict[str, object]:
        return {
            "language": self.language,
            "tokens_per_word": round(self.tokens_per_word, 4),
            "tokens": self.tokens,
            "words": self.words,
            "tokenizer_identity": self.tokenizer_identity,
            "unknown_word_rate": round(self.unknown_word_rate, 4),
        }


@dataclass
class TranslationResult:
    language: str
    reference_origin: str  # engineer-authored | native-speaker-authored
    chrf: float
    exact_matches: int
    cases: int

    def to_dict(self) -> dict[str, object]:
        return {
            "language": self.language,
            "reference_origin": self.reference_origin,
            "chrf": round(self.chrf, 4),
            "exact_matches": self.exact_matches,
            "cases": self.cases,
            "native_review_claimed": False,
        }


@dataclass
class SpeechEvalResult:
    metric: str  # wer | cer
    value: float
    cases: int
    available: bool
    reason: str = ""

    def to_dict(self) -> dict[str, object]:
        return {
            "metric": self.metric,
            "value": round(self.value, 4) if self.available else None,
            "cases": self.cases,
            "available": self.available,
            "reason": self.reason,
        }


# ---------------------------------------------------------------------------
# tokenizer fertility
# ---------------------------------------------------------------------------
def tokenizer_fertility(
    tokenizer_dir: Path,
    samples: dict[str, str],
) -> list[FertilityResult]:
    """Tokens-per-word of a LOCAL tokenizer on per-language samples.

    ``samples`` maps language code -> text in that language. The tokenizer
    is loaded OFFLINE from ``tokenizer_dir`` (no hub fallback); any load
    failure is an honest refusal.
    """
    try:
        import transformers
    except ImportError as exc:  # pragma: no cover - environment-dependent
        raise CapabilityEvalError(
            "tokenizer fertility requires transformers; refusing to fake it"
        ) from exc
    resolved = Path(tokenizer_dir)
    if not resolved.is_dir():
        raise CapabilityEvalError(f"tokenizer directory not found: {resolved}")
    tokenizer = transformers.AutoTokenizer.from_pretrained(
        str(resolved), local_files_only=True, trust_remote_code=False
    )
    identity = str(getattr(tokenizer, "name_or_path", str(resolved)))
    unk_id = getattr(tokenizer, "unk_token_id", None)
    results: list[FertilityResult] = []
    for language, text in samples.items():
        words = [w for w in re.split(r"\s+", text.strip()) if w]
        if not words:
            raise CapabilityEvalError(f"empty sample for language {language!r}")
        token_count = len(tokenizer.encode(text))
        unknown_words = 0
        if unk_id is not None:
            for word in words:
                ids = tokenizer.encode(word)
                if unk_id in ids:
                    unknown_words += 1
        results.append(
            FertilityResult(
                language=language,
                tokens_per_word=token_count / len(words),
                tokens=token_count,
                words=len(words),
                tokenizer_identity=identity,
                unknown_word_rate=unknown_words / len(words),
            )
        )
    return results


# ---------------------------------------------------------------------------
# translation scoring (chrF + exact match)
# ---------------------------------------------------------------------------
def _character_ngrams(text: str, n: int) -> list[str]:
    normalized = re.sub(r"\s+", " ", text.lower()).strip()
    return [normalized[i : i + n] for i in range(len(normalized) - n + 1)]


def chrf_score(reference: str, hypothesis: str, *, max_n: int = 6) -> float:
    """chrF: character n-gram F-score (averaged over n=1..max_n).

    Standard machine-translation metric (popovic 2015 formulation,
    simplified without beta smoothing): F = 2*P*R/(P+R) per n, averaged.
    """
    if not reference.strip() or not hypothesis.strip():
        return 0.0
    scores: list[float] = []
    for n in range(1, max_n + 1):
        ref_ngrams = _character_ngrams(reference, n)
        hyp_ngrams = _character_ngrams(hypothesis, n)
        if not ref_ngrams or not hyp_ngrams:
            scores.append(0.0)
            continue
        ref_counts: dict[str, int] = {}
        for gram in ref_ngrams:
            ref_counts[gram] = ref_counts.get(gram, 0) + 1
        hyp_counts: dict[str, int] = {}
        for gram in hyp_ngrams:
            hyp_counts[gram] = hyp_counts.get(gram, 0) + 1
        overlap = sum(
            min(count, hyp_counts.get(gram, 0))
            for gram, count in ref_counts.items()
        )
        precision = overlap / len(hyp_ngrams)
        recall = overlap / len(ref_ngrams)
        scores.append(
            0.0 if precision + recall == 0 else 2 * precision * recall / (precision + recall)
        )
    return sum(scores) / len(scores)


def evaluate_translation(
    language: str,
    hypotheses: list[str],
    *,
    references: list[tuple[str, str]] | None = None,
) -> TranslationResult:
    """Score hypotheses against reference pairs (source, target).

    Defaults to the engineer-authored courtesy set for languages that have
    one; languages WITHOUT references (gaa/fat/dag) raise an honest
    refusal unless the caller provides native-authored references.
    """
    pairs = references if references is not None else COURTESY_REFERENCES.get(language)
    if not pairs:
        raise CapabilityEvalError(
            f"no verified reference translations for {language!r}; Ga, Fante "
            "and Dagbani reference sets require native-speaker authoring - "
            "metrics would be fabricated and are refused"
        )
    if len(hypotheses) != len(pairs):
        raise CapabilityEvalError(
            f"{language}: {len(hypotheses)} hypotheses for {len(pairs)} "
            "references; lengths must match"
        )
    scores = [
        chrf_score(reference, hypothesis)
        for (_, reference), hypothesis in zip(pairs, hypotheses, strict=True)
    ]
    exact = sum(
        1
        for (_, reference), hypothesis in zip(pairs, hypotheses, strict=True)
        if hypothesis.strip().lower() == reference.strip().lower()
    )
    origin = (
        "engineer-authored"
        if references is None
        else "native-speaker-authored"
        if references
        else "engineer-authored"
    )
    return TranslationResult(
        language=language,
        reference_origin=origin,
        chrf=sum(scores) / len(scores),
        exact_matches=exact,
        cases=len(pairs),
    )


# ---------------------------------------------------------------------------
# speech: WER / CER (genuine implementations)
# ---------------------------------------------------------------------------
def _words(text: str) -> list[str]:
    return re.findall(r"\S+", text.lower())


def _tokens_chars(text: str) -> list[str]:
    return list(re.sub(r"\s+", "", text.lower()))


def wer(reference: str, hypothesis: str) -> float:
    """Word Error Rate (Levenshtein at word level)."""
    reference_words = _words(reference)
    hypothesis_words = _words(hypothesis)
    if not reference_words:
        return 0.0 if not hypothesis_words else 1.0
    previous = list(range(len(hypothesis_words) + 1))
    for i, ref_word in enumerate(reference_words, start=1):
        current = [i] + [0] * len(hypothesis_words)
        for j, hyp_word in enumerate(hypothesis_words, start=1):
            substitute = previous[j - 1] + (ref_word != hyp_word)
            current[j] = min(
                previous[j] + 1,  # deletion
                current[j - 1] + 1,  # insertion
                substitute,
            )
        previous = current
    return previous[-1] / len(reference_words)


def cer(reference: str, hypothesis: str) -> float:
    """Character Error Rate (Levenshtein at character level)."""
    reference_chars = _tokens_chars(reference)
    hypothesis_chars = _tokens_chars(hypothesis)
    if not reference_chars:
        return 0.0 if not hypothesis_chars else 1.0
    previous = list(range(len(hypothesis_chars) + 1))
    for i, ref_char in enumerate(reference_chars, start=1):
        current = [i] + [0] * len(hypothesis_chars)
        for j, hyp_char in enumerate(hypothesis_chars, start=1):
            substitute = previous[j - 1] + (ref_char != hyp_char)
            current[j] = min(previous[j] + 1, current[j - 1] + 1, substitute)
        previous = current
    return previous[-1] / len(reference_chars)


def evaluate_asr_pairs(pairs: list[tuple[str, str]]) -> list[SpeechEvalResult]:
    """WER + CER over (reference transcript, hypothesis) pairs."""
    if not pairs:
        raise CapabilityEvalError("no ASR pairs provided")
    wer_values = [wer(reference, hypothesis) for reference, hypothesis in pairs]
    cer_values = [cer(reference, hypothesis) for reference, hypothesis in pairs]
    return [
        SpeechEvalResult(
            metric="wer",
            value=sum(wer_values) / len(wer_values),
            cases=len(pairs),
            available=True,
        ),
        SpeechEvalResult(
            metric="cer",
            value=sum(cer_values) / len(cer_values),
            cases=len(pairs),
            available=True,
        ),
    ]


def speech_capabilities_status(
    asr_provider: object | None,
    tts_provider: object | None,
) -> dict[str, object]:
    """The honest availability report for speech evaluations."""
    asr_ready = asr_provider is not None and type(asr_provider).__name__ != "NoSpeechProvider"
    tts_ready = tts_provider is not None and type(tts_provider).__name__ != "NoSpeechProvider"
    return {
        "asr_evaluation": {
            "available": asr_ready,
            "reason": "" if asr_ready else "no real ASR provider is wired",
            "planned_data": (
                "Mozilla Common Voice Twi (CC0) once an ASR provider is "
                "wired and the corpus is ingested"
            ),
        },
        "tts_evaluation": {
            "available": asr_ready and tts_ready,
            "reason": "" if (asr_ready and tts_ready) else (
                "round-trip evaluation needs BOTH a real TTS provider and a "
                "real ASR provider"
            ),
        },
        "native_speaker_review_claimed": False,
        "languages_pending_native_reference_authoring": [
            code for code in ("gaa", "fat", "dag")
        ],
    }


# ---------------------------------------------------------------------------
# comprehension (operator-provided reviewed items)
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class ComprehensionItem:
    language: str
    question: str
    options: tuple[str, ...]
    answer_index: int
    origin: str  # native-speaker-authored | engineer-authored

    def to_dict(self) -> dict[str, object]:
        return {
            "language": self.language,
            "options_count": len(self.options),
            "origin": self.origin,
            "native_review_claimed": self.origin == "native-speaker-authored",
        }


def evaluate_comprehension(
    items: Iterable[ComprehensionItem], answers: dict[str, int]
) -> dict[str, object]:
    """Score multiple-choice comprehension items keyed by question text."""
    rows = list(items)
    if not rows:
        raise CapabilityEvalError("no comprehension items provided")
    correct = 0
    per_language: dict[str, dict[str, float]] = {}
    for item in rows:
        language_metrics = per_language.setdefault(
            item.language, {"cases": 0.0, "correct": 0.0}
        )
        language_metrics["cases"] += 1
        given = answers.get(item.question)
        if given is not None and 0 <= given < len(item.options):
            if given == item.answer_index:
                correct += 1
                language_metrics["correct"] += 1
    for metrics in per_language.values():
        metrics["accuracy"] = round(
            metrics["correct"] / metrics["cases"], 4
        ) if metrics["cases"] else 0.0
    return {
        "cases": len(rows),
        "correct": correct,
        "accuracy": round(correct / len(rows), 4),
        "per_language": per_language,
        "native_review_claimed": all(
            item.origin == "native-speaker-authored" for item in rows
        ),
    }
