"""Multilingual conversation handling (DIRECTIVE 006 Task 5).

Language preferences and per-conversation language routing with honest
capability gating:

  * A user preference selects a PRIMARY language and a FALLBACK language
    (default: English). Preferences are validated against the registry.
  * ``build_language_instruction`` produces the system-prompt instruction
    for the requested language - but ONLY when the registry marks the
    language's generation as wired. A Ghanaian language without verified
    capability produces an HONEST instruction instead: the assistant may
    attempt basic courtesy responses but must NOT pretend fluency, and the
    platform records the response as unverified in that language.
  * ``resolve_language_plan`` is the single entry the chat route uses; the
    returned plan is persisted with the message so multilingual behaviour
    is auditable.
"""
from __future__ import annotations

from dataclasses import dataclass

from lightworld_ai.languages.registry import LanguageCode, language_for


@dataclass(frozen=True)
class LanguagePlan:
    requested: str
    effective: str
    generation_supported: bool
    instruction: str
    honesty_note: str


DEFAULT_LANGUAGE = LanguageCode.EN.value


def resolve_language_plan(
    requested: str | None,
    *,
    fallback: str = DEFAULT_LANGUAGE,
) -> LanguagePlan:
    """Compute the honest language plan for one chat turn."""
    requested_code = (requested or "").strip().lower()
    spec = language_for(requested_code) if requested_code else None

    # Unknown language codes fall back (recorded, never guessed).
    if requested_code and spec is None:
        fallback_spec = language_for(fallback) or language_for(DEFAULT_LANGUAGE)
        assert fallback_spec is not None  # registry invariant
        return LanguagePlan(
            requested=requested_code,
            effective=fallback_spec.code,
            generation_supported=fallback_spec.generation,
            instruction=_supported_instruction(fallback_spec.code, fallback_spec.name),
            honesty_note=(
                f"requested language {requested_code!r} is not registered; "
                f"fell back to {fallback_spec.code}"
            ),
        )

    if spec is None:
        spec = language_for(DEFAULT_LANGUAGE)
        assert spec is not None  # registry invariant

    if spec.generation:
        return LanguagePlan(
            requested=spec.code,
            effective=spec.code,
            generation_supported=True,
            instruction=_supported_instruction(spec.code, spec.name),
            honesty_note="",
        )

    # Registered but NOT generation-capable (all Ghanaian languages today):
    # the instruction is honest about the platform's limits.
    return LanguagePlan(
        requested=spec.code,
        effective=spec.code,
        generation_supported=False,
        instruction=(
            f"The user requested {spec.name} ({spec.native_name}). The "
            "platform's verified generation capability in this language is "
            "NOT yet established. Respond with simple courtesy phrases in "
            f"{spec.name} where you are confident, state clearly that "
            "verified {lang} answers are not yet available, and offer to "
            "continue in English. Never fabricate fluency or invent "
            f"{spec.name} facts."
        ).format(lang=spec.name),
        honesty_note=(
            f"{spec.name} generation is not verified; the response is "
            "unverified in that language and English fallback is instructed."
        ),
    )


def _supported_instruction(code: str, name: str) -> str:
    return (
        f"Respond in {name} ({code}). Grounded-citation rules apply "
        "unchanged regardless of language: answer only from approved "
        "passages, cite with [n] markers, and refuse when evidence is "
        "insufficient."
    )


@dataclass(frozen=True)
class LanguagePreference:
    primary_language: str
    fallback_language: str


def validate_preference(primary: str, fallback: str) -> tuple[bool, str]:
    """Both codes must be registered and different when primary is
    not generation-capable (otherwise the fallback is meaningless)."""
    primary_spec = language_for(primary)
    if primary_spec is None:
        return False, f"unknown language code: {primary}"
    fallback_spec = language_for(fallback)
    if fallback_spec is None:
        return False, f"unknown fallback language code: {fallback}"
    if primary == fallback:
        return False, "fallback language must differ from the primary language"
    return True, ""


# ----------------------------------------------------------------------
# Code-switching detection (DIRECTIVE 013 Task 3 — LumiLingua)
# ----------------------------------------------------------------------

# High-frequency, unambiguous Ghanaian-language markers (romanized).
# Deliberately CONSERVATIVE: only words that are not English words and
# are established Ghanaian vocabulary. Detection is a recorded SIGNAL for
# the plan, never a fluency claim.
_GHANAIAN_MARKERS: dict[str, frozenset[str]] = {
    # Only UNAMBIGUOUS markers: words that are not ordinary English words.
    # Short ambiguous function words (me/wo/ye/na/de/ti...) are deliberately
    # excluded — counting them produced false positives on plain English.
    "tw": frozenset(
        {
            "medaase", "akwaaba", "dabi", "yɛfrɛ", "adekyee",
            "koforidua", "asem", "kɛse", "ahoɔden", "amanɔne",
            "abɔfra", "abusua", "ɔman", "ɛyɛ", "meda",
        }
    ),
    "ee": frozenset(
        {
            "akpe", "woezɔ", "migbe", "nuto", "klama",
            "xexe", "afɔfi", "gbedu", "nugbɔ",
        }
    ),
    "gaa": frozenset(
        {"ataya", "oyatoo", "kwaakwei", "abɔ", "mɔi"}
    ),
    "fat": frozenset({"eka", "mbra", "foforo", "hyɛase", "mbanyin"}),
    "dag": frozenset(
        {"ninyera", "naagban", "pahili", "beligu", "biɛhigu", "suhudoo"}
    ),
}

_ENGLISH_FUNCTION_HINTS = frozenset(
    {"the", "is", "and", "what", "when", "how", "please", "about", "can"}
)


@dataclass(frozen=True)
class CodeSwitchingSignal:
    """A recorded observation that one turn mixes languages.

    This is a detection SIGNAL for planning and audit — it is NOT a
    fluency or capability claim, and the plan's honesty rules apply
    unchanged to mixed-language turns.
    """

    detected: bool
    primary_ghanaian: str  # registry code of the dominant Ghanaian part
    ghanaian_word_fraction: float
    mixed_with_english: bool
    note: str

    def to_dict(self) -> dict[str, object]:
        return {
            "detected": self.detected,
            "primary_ghanaian": self.primary_ghanaian,
            "ghanaian_word_fraction": round(self.ghanaian_word_fraction, 3),
            "mixed_with_english": self.mixed_with_english,
            "note": self.note,
        }


def detect_code_switching(text: str) -> CodeSwitchingSignal:
    """Detect Ghanaian-English code-switching in one message.

    Deterministic, offline and conservative: a Ghanaian language is
    detected only when at least two distinct Ghanaian markers from the
    SAME language appear (or one marker plus a language-specific letter
    such as ɛ/ɔ for Twi). English co-presence is measured against a
    small English function-word set. The dominant Ghanaian language is
    the one with the most markers; ties break in registry order.
    """
    words = [w.strip(".,!?;:'\"()[]").lower() for w in text.split()]
    words = [w for w in words if w]
    if not words:
        return CodeSwitchingSignal(
            detected=False,
            primary_ghanaian="",
            ghanaian_word_fraction=0.0,
            mixed_with_english=False,
            note="empty message",
        )
    counts: dict[str, int] = {}
    for code, markers in _GHANAIAN_MARKERS.items():
        counts[code] = sum(1 for w in words if w in markers)
    # Twi-specific letters (ɛ/ɔ) are strong single-token evidence: one
    # letter observation counts as one additional Twi marker (so a single
    # Twi marker word PLUS the letter is enough; a lone letter is not).
    if "ɛ" in text.lower() or "ɔ" in text.lower():
        counts["tw"] = counts.get("tw", 0) + 1
    best_code = ""
    best = 0
    for code in ("tw", "ee", "gaa", "fat", "dag"):
        if counts.get(code, 0) > best:
            best = counts[code]
            best_code = code
    ghanaian_total = sum(counts.values())
    english_function = sum(1 for w in words if w in _ENGLISH_FUNCTION_HINTS)
    detected = best >= 2
    mixed = detected and english_function > 0
    fraction = ghanaian_total / len(words) if detected else 0.0
    if not detected:
        note = (
            "no Ghanaian code-switching detected (fewer than two markers "
            "of any single Ghanaian language)"
        )
    else:
        spec = language_for(best_code)
        name = spec.name if spec is not None else best_code
        note = (
            f"code-switched turn: dominant Ghanaian language {name} "
            f"({best_code}) with {best} marker(s) among {len(words)} words; "
            + (
                "English present alongside"
                if mixed
                else "no English function words detected"
            )
            + "; this is a routing signal, not a fluency claim"
        )
    return CodeSwitchingSignal(
        detected=detected,
        primary_ghanaian=best_code if detected else "",
        ghanaian_word_fraction=fraction,
        mixed_with_english=mixed,
        note=note,
    )


__all__ = [
    "DEFAULT_LANGUAGE",
    "CodeSwitchingSignal",
    "LanguagePlan",
    "LanguagePreference",
    "detect_code_switching",
    "resolve_language_plan",
    "validate_preference",
]
