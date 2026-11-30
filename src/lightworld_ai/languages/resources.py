"""Ghanaian language resource register (DIRECTIVE 010 Task 4).

Research record of ACTUAL commercially permitted language models and
datasets for the five priority Ghanaian languages (Twi, Ewe, Ga, Fante,
Dagbani). Every entry carries primary evidence + retrieval date. The
status vocabulary mirrors the acquisition register (DIRECTIVE 010 Task 2):

* ``commercial-use-permitted`` - the license explicitly allows commercial
  use (e.g. CC0, CC BY 4.0); attribution/share-alike conditions recorded.
* ``share-alike`` - commercial use permitted WITH share-alike obligations
  (e.g. CC BY-SA 4.0 derivatives of the corpus).
* ``noncommercial-only`` - e.g. CC BY-NC 4.0.
* ``unverified`` - rights not yet verified; nothing may be used.

Findings (retrieved 2026-11-30):
* Mozilla Common Voice - Twi: CC0-1.0 (Scripted Speech 27.0, 996 clips,
  released 2026-09-17). CC0: commercial use permitted without restriction.
* FLORES+ (openlanguagedata/flores_plus): CC BY-SA 4.0, 200+ language
  varieties, dev/devtest splits; intended for EVALUATION (explicitly NOT
  for training). Language coverage for our five targets must be checked
  per language code before any use is planned.
* GhanaNLP community corpora (ghana-corpus, ghana-bible-combined-90k,
  navigation-corpus-twi): CC BY-NC 4.0 - non-commercial only.
* GhanaNLP/ghanaian-nlp-datasets-models: curation repository; per-item
  licenses must be verified before use.
* mGhana-ST (AdwumaTech) and KASA-42: license verification PENDING -
  recorded as unverified until the license text is read from the source.
"""
from __future__ import annotations

from dataclasses import dataclass

RESOURCE_RETRIEVED_ON = "2026-11-30"

RESOURCE_STATUS_PERMITTED = "commercial-use-permitted"
RESOURCE_STATUS_SHARE_ALIKE = "commercial-use-permitted-share-alike"
RESOURCE_STATUS_NONCOMMERCIAL = "noncommercial-only"
RESOURCE_STATUS_UNVERIFIED = "unverified"

PERMITTED_STATUSES = (
    RESOURCE_STATUS_PERMITTED,
    RESOURCE_STATUS_SHARE_ALIKE,
)

# ISO 639-3 codes for the five priority languages (FLORES+/NLLB style).
PRIORITY_LANGUAGE_CODES: dict[str, str] = {
    "tw": "twi",      # Twi
    "ee": "ewe",      # Ewe
    "gaa": "gaa",     # Ga
    "fat": "fat",     # Fante
    "dag": "dag",     # Dagbani
}


@dataclass(frozen=True)
class LanguageResource:
    """One researched language resource with its exact license evidence."""

    resource_id: str
    name: str
    provider: str
    languages: tuple[str, ...]  # ISO 639-3 codes covered (verified subset)
    resource_kind: str  # text-corpus | parallel-eval | speech-corpus | model
    license: str
    status: str
    evidence_url: str
    evidence_quote: str
    retrieved_on: str = RESOURCE_RETRIEVED_ON
    intended_use_note: str = ""

    def to_dict(self) -> dict[str, object]:
        return {
            "resource_id": self.resource_id,
            "name": self.name,
            "provider": self.provider,
            "languages": list(self.languages),
            "resource_kind": self.resource_kind,
            "license": self.license,
            "status": self.status,
            "evidence_url": self.evidence_url,
            "evidence_quote": self.evidence_quote,
            "retrieved_on": self.retrieved_on,
            "intended_use_note": self.intended_use_note,
        }


LANGUAGE_RESOURCES: tuple[LanguageResource, ...] = (
    LanguageResource(
        resource_id="RES-CV-TWI-CC0",
        name="Mozilla Common Voice - Twi (Scripted Speech 27.0)",
        provider="Mozilla Foundation",
        languages=("twi",),
        resource_kind="speech-corpus",
        license="CC0-1.0",
        status=RESOURCE_STATUS_PERMITTED,
        evidence_url="https://mozilladatacollective.com/datasets/cmu5oplv600yemi07eiv63hz9",
        evidence_quote=(
            "License: CC0-1.0. Release Date: 9/17/2026. A collection of read "
            "speech recordings in Twi (Twi). The dataset contains 996 clips."
        ),
        intended_use_note=(
            "CC0: commercial ASR training/evaluation permitted without "
            "restriction. 996 clips is a SMALL corpus - record dataset size "
            "alongside any result."
        ),
    ),
    LanguageResource(
        resource_id="RES-FLORES-PLUS",
        name="FLORES+ multilingual MT evaluation benchmark",
        provider="Open Language Data Initiative (OLDI)",
        languages=(),  # per-language coverage MUST be verified before use
        resource_kind="parallel-eval",
        license="CC BY-SA 4.0",
        status=RESOURCE_STATUS_SHARE_ALIKE,
        evidence_url="https://huggingface.co/datasets/openlanguagedata/flores_plus",
        evidence_quote=(
            "FLORES+ is a multilingual machine translation benchmark "
            "released under CC BY-SA 4.0 ... It should not be used as "
            "training data."
        ),
        intended_use_note=(
            "Evaluation ONLY (card explicitly forbids training use). "
            "Share-alike applies to derivatives. Per-language coverage for "
            "twi/ewe/gaa/fat/dag must be verified from the dataset itself "
            "before planning an evaluation run; no coverage is claimed here."
        ),
    ),
    LanguageResource(
        resource_id="RES-GHANANLP-GHANA-CORPUS",
        name="ghananlpcommunity/ghana-corpus (Twi/Ewe/Ga + 16 languages)",
        provider="Ghana NLP Community",
        languages=("twi", "ewe", "gaa"),
        resource_kind="text-corpus",
        license="CC BY-NC 4.0",
        status=RESOURCE_STATUS_NONCOMMERCIAL,
        evidence_url="https://huggingface.co/datasets/ghananlpcommunity/ghana-corpus",
        evidence_quote=("License: cc-by-nc-4.0 (dataset card)."),
        intended_use_note=(
            "Non-commercial research/evaluation only; commercial training "
            "REFUSED without written permission."
        ),
    ),
    LanguageResource(
        resource_id="RES-GHANANLP-BIBLE-90K",
        name="ghana-bible-combined-90k-twi-ewe-dagbani",
        provider="Ghana NLP Community",
        languages=("twi", "ewe", "dag"),
        resource_kind="text-corpus",
        license="CC BY-NC 4.0",
        status=RESOURCE_STATUS_NONCOMMERCIAL,
        evidence_url=(
            "https://huggingface.co/datasets/ghananlpcommunity/"
            "ghana-bible-combined-90k-twi-ewe-dagbani"
        ),
        evidence_quote=(
            "This dataset is shared under CC BY-NC 4.0, which means you are "
            "free to use, share, and adapt it for non-commercial purposes."
        ),
        intended_use_note="Non-commercial use only.",
    ),
    LanguageResource(
        resource_id="RES-KASA42-ASR",
        name="KASA-42 CTC ASR checkpoint (42 Ghanaian language subsets)",
        provider="GhanaNLP community (Prince Nasamu Alhassan)",
        languages=("twi", "ewe", "gaa", "dag"),  # claimed coverage; license UNVERIFIED
        resource_kind="model",
        license="UNVERIFIED",
        status=RESOURCE_STATUS_UNVERIFIED,
        evidence_url="https://huggingface.co/ghananlpcommunity/kasa42-asr",
        evidence_quote=(
            "A single CTC checkpoint that transcribes 42 Ghanaian language "
            "subsets ... license text not verified on the retrieval date."
        ),
        intended_use_note=(
            "Nothing may be used until the model license is read and "
            "verified from the source."
        ),
    ),
    LanguageResource(
        resource_id="RES-MGHANA-ST",
        name="mGhana-ST speech dataset (Twi/Ewe/Ga, 7800+ annotated clips)",
        provider="AdwumaTech",
        languages=("twi", "ewe", "gaa"),
        resource_kind="speech-corpus",
        license="UNVERIFIED",
        status=RESOURCE_STATUS_UNVERIFIED,
        evidence_url="https://adwumatech.ai/blog/mghana-speech-dataset",
        evidence_quote=(
            "Open-source African language speech dataset with more than "
            "7800 annotated audio samples in Twi, Ewe, and Ga; license text "
            "not verified on the retrieval date."
        ),
        intended_use_note="Nothing may be used until the license is verified.",
    ),
)


class ResourceValidationError(ValueError):
    """The language resource register violates its fail-closed rules."""


def validate_language_resources() -> list[str]:
    """Fail-closed validation of the register."""
    violations: list[str] = []
    seen: set[str] = set()
    for resource in LANGUAGE_RESOURCES:
        if resource.resource_id in seen:
            violations.append(f"{resource.resource_id}: duplicate id")
        seen.add(resource.resource_id)
        if resource.status == RESOURCE_STATUS_UNVERIFIED:
            if resource.license == "UNVERIFIED" and not resource.evidence_url:
                violations.append(f"{resource.resource_id}: unverified without evidence URL")
            continue
        if not resource.license or resource.license == "UNVERIFIED":
            violations.append(f"{resource.resource_id}: non-unverified entry lacks a license")
        if not resource.evidence_quote or not resource.evidence_url:
            violations.append(f"{resource.resource_id}: evidence incomplete")
        if (
            resource.status == RESOURCE_STATUS_PERMITTED
            and "CC0" not in resource.license
            and "BY-NC" in resource.license
        ):
            violations.append(f"{resource.resource_id}: NC license marked as permitted")
        if resource.status == RESOURCE_STATUS_NONCOMMERCIAL and "NC" not in resource.license:
            violations.append(f"{resource.resource_id}: non-NC license marked noncommercial")
    return violations


def commercially_permitted_resources(
    language_code_iso639_3: str | None = None,
) -> list[LanguageResource]:
    """Resources whose license permits commercial use (optionally filtered)."""
    result = []
    for resource in LANGUAGE_RESOURCES:
        if resource.status not in PERMITTED_STATUSES:
            continue
        if language_code_iso639_3 is not None and (
            language_code_iso639_3 not in resource.languages
        ):
            continue
        result.append(resource)
    return result


def coverage_report() -> dict[str, object]:
    """Honest per-language coverage of PERMITTED resources."""
    report: dict[str, object] = {}
    for code, iso in PRIORITY_LANGUAGE_CODES.items():
        permitted = commercially_permitted_resources(iso)
        report[iso] = {
            "registry_code": code,
            "commercially_permitted_resources": [
                r.resource_id for r in permitted
            ],
            "unverified_or_nc_resources": [
                r.resource_id
                for r in LANGUAGE_RESOURCES
                if r.status not in PERMITTED_STATUSES and iso in r.languages
            ],
        }
    return report
