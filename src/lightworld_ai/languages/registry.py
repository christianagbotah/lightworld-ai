"""Language registry (DIRECTIVE 006 Task 5).

Every language carries per-capability status that reflects what is ACTUALLY
implemented:

  * ``retrieval``  - approved sources exist in this language for grounded
    retrieval (English: yes, via the labelled synthetic fixtures; Ghanaian
    languages: NO verified corpora yet).
  * ``generation`` - the generation stack handles this language reliably
    enough to serve (English: yes; Ghanaian languages: UNPROVEN - no
    verified evaluation exists, so this stays False).
  * ``evaluation`` - verified benchmark items exist for this language
    (English: yes via LumiBench-GH synthetic+verified item workflow;
    Ghanaian languages: no verified items yet).
  * ``asr`` / ``tts`` - a speech engine is configured (none yet anywhere).

Language status levels:
    ``interface-only``    - the language is registered; nothing is wired.
    ``corpus-pending``    - interfaces are ready and corpora are being
                            sourced; no verified capability yet.
    ``supported``         - retrieval AND generation wired AND evaluated.

Extensibility: ``register_language`` appends new Ghanaian languages
(Ewe, Ga, Fante and Dagbani ship registered; more may be added at runtime).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum


class LanguageStatus(StrEnum):
    INTERFACE_ONLY = "interface-only"
    CORPUS_PENDING = "corpus-pending"
    SUPPORTED = "supported"


class LanguageCode(StrEnum):
    EN = "en"
    TWI = "tw"
    EWE = "ee"
    GA = "gaa"
    FANTE = "fat"
    DAGBANI = "dag"


@dataclass(frozen=True)
class LanguageSpec:
    code: str
    name: str
    native_name: str
    status: LanguageStatus
    retrieval: bool = False
    generation: bool = False
    evaluation: bool = False
    asr: bool = False
    tts: bool = False
    notes: str = ""
    # Scripts/writing conventions recorded for future tokenizers/evals.
    script: str = "Latin"
    metadata: dict = field(default_factory=dict)

    def public(self) -> dict[str, object]:
        return {
            "code": self.code,
            "name": self.name,
            "native_name": self.native_name,
            "status": str(self.status),
            "capabilities": {
                "retrieval": self.retrieval,
                "generation": self.generation,
                "evaluation": self.evaluation,
                "speech_recognition": self.asr,
                "speech_synthesis": self.tts,
            },
            "notes": self.notes,
            "script": self.script,
        }


_ENGLISH = LanguageSpec(
    code=LanguageCode.EN.value,
    name="English",
    native_name="English",
    status=LanguageStatus.SUPPORTED,
    retrieval=True,
    generation=True,
    evaluation=True,
    notes=(
        "Fully wired: grounded retrieval over approved (currently labelled "
        "synthetic) sources, generation, and LumiBench-GH evaluation "
        "workflow. Synthetic-fixture labelling still applies to retrieval."
    ),
)

# The five priority Ghanaian languages. All are REGISTERED with their
# native names recorded; none has verified corpora or evaluated capability
# yet - honestly ``corpus-pending``. Registering a language is a routing
# and data-planning decision, NEVER a capability claim.
_GHANAIAN: tuple[LanguageSpec, ...] = (
    LanguageSpec(
        code=LanguageCode.TWI.value,
        name="Twi",
        native_name="Twi",
        status=LanguageStatus.CORPUS_PENDING,
        notes=(
            "Priority Ghanaian language. Interfaces ready; verified text "
            "corpora and evaluated generation are pending. No accuracy "
            "results exist and none may be claimed."
        ),
        metadata={"priority": 1, "dialects": ["Asante", "Akuapem"]},
    ),
    LanguageSpec(
        code=LanguageCode.EWE.value,
        name="Ewe",
        native_name="E\u028begbe",
        status=LanguageStatus.CORPUS_PENDING,
        notes=(
            "Priority Ghanaian language. Interfaces ready; verified corpora "
            "pending. No capability is claimed."
        ),
        metadata={"priority": 2},
    ),
    LanguageSpec(
        code=LanguageCode.GA.value,
        name="Ga",
        native_name="G\u0103",
        status=LanguageStatus.CORPUS_PENDING,
        notes=(
            "Priority Ghanaian language (Greater Accra). Interfaces ready; "
            "verified corpora pending. No capability is claimed."
        ),
        metadata={"priority": 3},
    ),
    LanguageSpec(
        code=LanguageCode.FANTE.value,
        name="Fante",
        native_name="Fante",
        status=LanguageStatus.CORPUS_PENDING,
        notes=(
            "Priority Ghanaian language (Central/Western regions). Interfaces "
            "ready; verified corpora pending. No capability is claimed."
        ),
        metadata={"priority": 4},
    ),
    LanguageSpec(
        code=LanguageCode.DAGBANI.value,
        name="Dagbani",
        native_name="Dagbanli",
        status=LanguageStatus.CORPUS_PENDING,
        notes=(
            "Priority Ghanaian language (Northern region). Interfaces ready; "
            "verified corpora pending. No capability is claimed."
        ),
        metadata={"priority": 5},
    ),
)

_LANGUAGES: dict[str, LanguageSpec] = {
    spec.code: spec for spec in (_ENGLISH, *_GHANAIAN)
}


def registry() -> dict[str, LanguageSpec]:
    return dict(_LANGUAGES)


def language_for(code: str) -> LanguageSpec | None:
    return _LANGUAGES.get((code or "").strip().lower())


def register_language(spec: LanguageSpec) -> LanguageSpec:
    """Extensibility point: add another Ghanaian language.

    Raises when the code collides with an existing entry (codes are
    immutable once registered). Registering does NOT grant capabilities.
    """
    key = spec.code.strip().lower()
    if key in _LANGUAGES:
        raise ValueError(f"language already registered: {key}")
    normalized = LanguageSpec(
        code=key,
        name=spec.name,
        native_name=spec.native_name,
        status=spec.status,
        retrieval=spec.retrieval,
        generation=spec.generation,
        evaluation=spec.evaluation,
        asr=spec.asr,
        tts=spec.tts,
        notes=spec.notes,
        script=spec.script,
        metadata=dict(spec.metadata),
    )
    _LANGUAGES[key] = normalized
    return normalized


def as_public_list() -> list[dict[str, object]]:
    return [spec.public() for spec in _LANGUAGES.values()]


def codes() -> tuple[str, ...]:
    return tuple(_LANGUAGES.keys())
