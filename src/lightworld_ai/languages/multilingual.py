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
