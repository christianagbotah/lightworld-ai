"""Language-specific evaluation contracts and speech interfaces
(DIRECTIVE 006 Task 5).

Evaluation contract - the anti-fabrication rule:

    A language evaluation may ONLY produce metrics from benchmark items
    whose ``origin`` is ``verified`` in the requested language. All five
    priority Ghanaian languages currently have ZERO verified items, so
    :func:`evaluate_language_capability` returns a structured
    ``not-evaluable`` result instead of a number. An accuracy figure that
    cannot be traced to verified items is NEVER produced.

Speech interfaces - declared, not pretended:

    ``SpeechRecognitionInterface`` and ``SpeechSynthesisInterface`` define
    the future engine seams. The only implementation today is the honest
    ``NoSpeechProvider`` (reports ``available=False``); no engine is
    configured and none is simulated.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass

from lightworld_ai.languages.registry import LanguageSpec, language_for

# ---------------------------------------------------------------------------
# language-specific evaluation
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class LanguageEvalOutcome:
    language: str
    evaluable: bool
    verified_items: int
    metrics: dict | None
    reason: str


def evaluate_language_capability(
    language_code: str,
    *,
    verified_items: list[dict] | None = None,
    synthetic_items: list[dict] | None = None,
) -> LanguageEvalOutcome:
    """Evaluate a language ONLY from verified items (anti-fabrication).

    ``verified_items``/``synthetic_items`` are dicts with at least
    ``{"language": <code>, ...}``. Metrics are produced ONLY when at least
    one VERIFIED item exists in the requested language; synthetic items are
    counted for transparency but can never yield claimed capability.
    """
    spec = language_for(language_code)
    if spec is None:
        return LanguageEvalOutcome(
            language=language_code,
            evaluable=False,
            verified_items=0,
            metrics=None,
            reason=f"unknown language code: {language_code}",
        )
    verified = [
        item
        for item in (verified_items or [])
        if str(item.get("language", "")).lower() == spec.code
    ]
    synthetic_count = len(
        [
            item
            for item in (synthetic_items or [])
            if str(item.get("language", "")).lower() == spec.code
        ]
    )
    if not verified:
        return LanguageEvalOutcome(
            language=spec.code,
            evaluable=False,
            verified_items=0,
            metrics=None,
            reason=(
                f"no verified benchmark items exist for {spec.name}; metrics "
                f"would be fabricated and are refused "
                f"({synthetic_count} synthetic item(s) cannot substitute)"
            ),
        )
    return LanguageEvalOutcome(
        language=spec.code,
        evaluable=True,
        verified_items=len(verified),
        metrics={
            "note": "metrics require a scored run against the verified items",
            "verified_items": len(verified),
        },
        reason="verified items available; run the scoring harness to bind results",
    )


def language_eval_profile(spec: LanguageSpec) -> dict[str, object]:
    """The evaluation profile for one language (contract metadata)."""
    return {
        "language": spec.code,
        "name": spec.name,
        "evaluable_now": spec.evaluation,
        "requires": [
            "verified-origin benchmark items in this language",
            "reviewer-recorded item workflow (draft -> reviewed -> active)",
            "a bound evaluation run recording model+dataset artifact hashes",
        ],
        "prohibits": [
            "accuracy claims without verified items",
            "synthetic-only qualification",
            "cross-language metric transplants (English scores never "
            "represent Ghanaian-language capability)",
        ],
    }


# ---------------------------------------------------------------------------
# speech interfaces (declared, not pretended)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class SpeechCapability:
    available: bool
    provider: str
    languages: tuple[str, ...]
    detail: str


class SpeechRecognitionInterface(ABC):
    """Future ASR engine seam (Ghanaian languages included)."""

    name: str = "abstract-asr"

    @abstractmethod
    def transcribe(self, audio: bytes, *, language: str) -> SpeechCapability:
        """Transcribe audio; implementations must be honest about support."""


class SpeechSynthesisInterface(ABC):
    """Future TTS engine seam."""

    name: str = "abstract-tts"

    @abstractmethod
    def synthesize(self, text: str, *, language: str) -> SpeechCapability:
        """Synthesize speech; implementations must be honest about support."""


class NoSpeechProvider(SpeechRecognitionInterface, SpeechSynthesisInterface):
    """The honest default: NO speech engine is configured.

    Every call reports ``available=False`` with the concrete reason. The
    platform never simulates speech capabilities.
    """

    name = "none"

    def transcribe(self, audio: bytes, *, language: str) -> SpeechCapability:
        return SpeechCapability(
            available=False,
            provider=self.name,
            languages=(),
            detail=(
                "no speech recognition engine is configured; audio input is "
                "not processed and no transcription is simulated"
            ),
        )

    def synthesize(self, text: str, *, language: str) -> SpeechCapability:
        return SpeechCapability(
            available=False,
            provider=self.name,
            languages=(),
            detail=(
                "no speech synthesis engine is configured; text-to-speech "
                "output is not produced and none is simulated"
            ),
        )


def build_speech_provider(settings) -> NoSpeechProvider:  # type: ignore[no-untyped-def]
    """Fail-closed speech provider construction.

    The only available choice today is ``none``; a future engine requires
    explicit configuration and an honest capability probe before it is
    returned here.
    """
    choice = getattr(settings, "speech_provider", "none") or "none"
    if choice != "none":  # pragma: no cover - no engine exists yet
        raise ValueError(
            f"unknown speech provider: {choice}; no speech engine is "
            "implemented in this platform build"
        )
    return NoSpeechProvider()
