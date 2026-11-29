"""Media capability interfaces (DIRECTIVE 007 Task 6): Studio, Voice, Vision.

Provider-INDEPENDENT protocols for every media capability the platform
will offer, with an honesty contract enforced by construction:

  * NO provider ships configured. The default registry is empty, every
    capability reports ``unavailable`` with a concrete reason, and job
    submission REFUSES (409) instead of pretending to generate.
  * No paid provider is activated anywhere in this package; no output is
    ever fabricated. When an operator wires a real provider later, its
    name and parameters land in the job and asset provenance verbatim.
  * The Ghanaian-language voice capability validates language codes
    against the language registry (English, Twi, Ewe, Ga, Fante,
    Dagbani, ...) so a future voice model can never silently serve an
    unsupported language.

Capabilities:
  text-to-image, image-editing, image-understanding, ocr, text-to-video,
  speech-recognition, text-to-speech, speech-translation,
  ghanaian-voice (language-scoped speech synthesis + recognition).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol

from lightworld_ai.languages import registry as language_registry

CAPABILITIES: tuple[str, ...] = (
    "text-to-image",
    "image-editing",
    "image-understanding",
    "ocr",
    "text-to-video",
    "speech-recognition",
    "text-to-speech",
    "speech-translation",
    "ghanaian-voice",
)


class MediaProviderUnavailable(Exception):
    """No provider is configured for the capability (honest refusal)."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True)
class MediaProviderSpec:
    capability: str
    provider_name: str
    config_ref: str  # settings field the operator must configure


class MediaProvider(Protocol):
    """Protocol every media provider implements (added later, never now)."""

    name: str

    async def run(
        self, job_id: str, capability: str, params: dict[str, Any]
    ) -> dict[str, Any]:
        """Execute the job and return the raw provider result."""
        ...


class MediaProviderRegistry:
    """Empty by default. Operators register REAL providers explicitly."""

    def __init__(self) -> None:
        self._providers: dict[str, MediaProvider] = {}

    def register(self, capability: str, provider: MediaProvider) -> None:
        if capability not in CAPABILITIES:
            raise ValueError(f"unknown media capability: {capability}")
        self._providers[capability] = provider

    def provider_for(self, capability: str) -> MediaProvider:
        provider = self._providers.get(capability)
        if provider is None:
            raise MediaProviderUnavailable(
                f"capability {capability!r} has no configured provider on "
                "this deployment. The interface exists and every job would "
                "be tracked with provenance - but nothing is generated "
                "until an operator wires a real provider. No outputs are "
                "simulated."
            )
        return provider

    def status(self) -> list[dict[str, str]]:
        return [
            {
                "capability": capability,
                "provider": self._providers[capability].name
                if capability in self._providers
                else "",
                "available": "true" if capability in self._providers else "false",
            }
            for capability in CAPABILITIES
        ]


def validate_ghanaian_voice_language(code: str) -> tuple[bool, str]:
    """Language-scoping for the ghanaian-voice capability.

    The code must exist in the language registry. This validates SUPPORT,
    never quality: no accuracy claims are made or implied (the anti-
    fabrication contract in the language architecture holds).
    """
    spec = language_registry.language_for(code)
    if spec is None:
        return False, (
            f"language code {code!r} is not in the language registry; "
            f"supported codes are {sorted(language_registry.codes())}"
        )
    return True, ""
