"""Capability classification: deterministic, reproducible intent detection.

The seven platform capabilities (DIRECTIVE 008 Task 2). Classification is
INTENTIONALLY rule-based and deterministic - no model call, no randomness,
identical inputs always classify identically. Conservative by design:

  * a message only claims a specialised capability when explicit signals
    are present (generation verbs + language mentions, translate-to
    patterns, pure arithmetic, document-analysis nouns with analysis
    verbs, research/evidence phrasing);
  * anything ambiguous routes to general conversation, where the grounded
    chat stack and its citation guard already handle abstention honestly.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from enum import StrEnum


class Capability(StrEnum):
    GENERAL_CONVERSATION = "general-conversation"
    MATHEMATICAL_REASONING = "mathematical-reasoning"
    CODE_GENERATION = "code-generation"
    DOCUMENT_ANALYSIS = "document-analysis"
    EVIDENCE_RESEARCH = "evidence-research"
    GHANAIAN_TRANSLATION = "ghanaian-translation"
    STRUCTURED_DATA_ANALYSIS = "structured-data-analysis"


CAPABILITY_LABELS: dict[str, str] = {
    str(Capability.GENERAL_CONVERSATION): "General conversational intelligence",
    str(Capability.MATHEMATICAL_REASONING): "Mathematical reasoning",
    str(Capability.CODE_GENERATION): "Code generation",
    str(Capability.DOCUMENT_ANALYSIS): "Document analysis",
    str(Capability.EVIDENCE_RESEARCH): "Evidence-based research",
    str(Capability.GHANAIAN_TRANSLATION): "Ghanaian language translation",
    str(Capability.STRUCTURED_DATA_ANALYSIS): "Structured data analysis",
}

# Ghanaian languages supported by the platform language registry (labels a
# translation request may use, in English or common local spelling).
GHANAIAN_LANGUAGE_PATTERN = (
    r"\b(twi|asante?\s*twi|akuapem\s*twi|ewe|eʋe|ga|dagbani|dangme|"
    r"nzema|fante|fanti|hausa)\b"
)

_LANGUAGE_RE = re.compile(GHANAIAN_LANGUAGE_PATTERN, re.IGNORECASE)
_TRANSLATE_RE = re.compile(
    r"\btranslate\b|\btranslation\b|\brender\b.*\bin\b", re.IGNORECASE
)
_TRANSLATE_TO_RE = re.compile(
    rf".*\b(?:to|into|in)\s+(?:{GHANAIAN_LANGUAGE_PATTERN.strip('\\b()')})\b",
    re.IGNORECASE,
)

_CODE_LANGUAGE_RE = re.compile(
    r"\b(python|javascript|typescript|java|c\+\+|c#|go|golang|rust|ruby|"
    r"php|swift|kotlin|sql|bash|shell|html|css)\b",
    re.IGNORECASE,
)
_CODE_REQUEST_RE = re.compile(
    r"\b(write|generate|implement|build|create|refactor|fix|complete)\b"
    r"\b.*\b(function|functions|code|program|script|class|module|snippet|"
    r"routine|method|api|regex|query|algorithm)\b",
    re.IGNORECASE,
)
_CODE_BLOCK_RE = re.compile(r"```|def \w+\(|function \w+\(|class \w+\(")

_MATH_CHARS_ONLY_RE = re.compile(r"^[\d\s+\-*/^%().,×÷]+$")
_MATH_REQUEST_RE = re.compile(
    r"\b(calculate|compute|evaluate|what\s+is|whats|how\s+much\s+is|"
    r"how\s+much\s+does|total\s+of|sum\s+of|product\s+of)\b",
    re.IGNORECASE,
)
_PERCENTAGE_RE = re.compile(r"\b(\d+(?:\.\d+)?)\s*%\s*(?:of|off)\s*", re.IGNORECASE)
_HAS_DIGIT_RE = re.compile(r"\d")

_DOCUMENT_RE = re.compile(
    r"\b(document|docx|pdf|report|file|attachment|paper|memo|letter|"
    r"contract|invoice|receipt|presentation)\b",
    re.IGNORECASE,
)
_DOCUMENT_ACTION_RE = re.compile(
    r"\b(summar(y|ize|ise)|compare|diff|extract|analyse|analyze|key\s+points|"
    r"read|review|question|ask\s+about|answer\s+from)\b",
    re.IGNORECASE,
)

_STRUCTURED_RE = re.compile(
    r"\b(spreadsheet|excel|xlsx|workbook|csv|dataset|data\s+table|"
    r"table\s+of\s+(?:values|numbers|data)|column|cells?)\b",
    re.IGNORECASE,
)
_STRUCTURED_ACTION_RE = re.compile(
    r"\b(analyse|analyze|compute|calculate|total|sum|average|mean|"
    r"statistics|stats|trend|formula|column)\b",
    re.IGNORECASE,
)

_RESEARCH_RE = re.compile(
    r"\b(research|sources?|evidence|cite[d]?|citation[s]?|reference[s]?|"
    r"according\s+to|verify|verification|where\s+does\s+this\s+(?:come\s+from|"
    r"appear)|find\s+(?:the\s+)?(?:evidence|sources)|studies?|publication[s]?)\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class Classification:
    """One deterministic classification outcome."""

    capability: Capability
    confidence: float
    signals: tuple[str, ...] = field(default=())

    def to_dict(self) -> dict[str, object]:
        return {
            "capability": str(self.capability),
            "label": CAPABILITY_LABELS[str(self.capability)],
            "confidence": round(self.confidence, 3),
            "signals": list(self.signals),
        }


def _classify_math(message: str) -> Classification | None:
    stripped = message.strip().rstrip("?.")
    signals: list[str] = []
    if _PERCENTAGE_RE.search(message):
        signals.append("percentage-phrase")
    if _MATH_CHARS_ONLY_RE.match(stripped) and _HAS_DIGIT_RE.search(stripped):
        signals.append("pure-arithmetic")
    if _MATH_REQUEST_RE.search(message) and _HAS_DIGIT_RE.search(message):
        signals.append("math-request-verb")
    if len(signals) >= 1 and (signals[0] == "pure-arithmetic" or len(signals) >= 2):
        confidence = 0.95 if "pure-arithmetic" in signals else 0.75
        return Classification(
            Capability.MATHEMATICAL_REASONING, confidence, tuple(signals)
        )
    return None


def _classify_code(message: str) -> Classification | None:
    signals: list[str] = []
    if _CODE_REQUEST_RE.search(message):
        signals.append("code-request-verb")
    if _CODE_LANGUAGE_RE.search(message):
        signals.append("code-language")
    if _CODE_BLOCK_RE.search(message):
        signals.append("code-syntax")
    if len(signals) >= 2:
        return Classification(
            Capability.CODE_GENERATION, 0.9 if len(signals) >= 3 else 0.8,
            tuple(signals),
        )
    return None


def _classify_translation(message: str) -> Classification | None:
    if not _TRANSLATE_RE.search(message):
        return None
    languages = _LANGUAGE_RE.findall(message)
    if not languages:
        return None
    return Classification(
        Capability.GHANAIAN_TRANSLATION,
        0.9 if _TRANSLATE_TO_RE.search(message) else 0.7,
        ("translate-verb", f"ghanaian-language:{languages[0].strip().lower()}"),
    )


def _classify_document(message: str, *, attachments: list[str]) -> Classification | None:
    signals: list[str] = []
    if attachments:
        signals.append("attachment-present")
    if _DOCUMENT_RE.search(message):
        signals.append("document-noun")
    if _DOCUMENT_ACTION_RE.search(message):
        signals.append("document-action")
    # Attachment + action, or noun + action, claims the capability.
    if ("attachment-present" in signals or "document-noun" in signals) and (
        "document-action" in signals
    ):
        return Classification(Capability.DOCUMENT_ANALYSIS, 0.8, tuple(signals))
    return None


def _classify_structured(
    message: str, *, spreadsheet_attached: bool
) -> Classification | None:
    signals: list[str] = []
    if spreadsheet_attached:
        signals.append("spreadsheet-attached")
    if _STRUCTURED_RE.search(message):
        signals.append("structured-data-noun")
    if _STRUCTURED_ACTION_RE.search(message):
        signals.append("structured-data-action")
    if (
        "spreadsheet-attached" in signals or "structured-data-noun" in signals
    ) and "structured-data-action" in signals:
        return Classification(
            Capability.STRUCTURED_DATA_ANALYSIS, 0.85, tuple(signals)
        )
    return None


def _classify_research(message: str) -> Classification | None:
    hits = _RESEARCH_RE.findall(message)
    if len(hits) >= 2:
        return Classification(
            Capability.EVIDENCE_RESEARCH, 0.75, ("research-phrasing",)
        )
    return None


def classify(message: str, *, attachment_kinds: list[str] | None = None) -> Classification:
    """Deterministically classify a message into one capability.

    ``attachment_kinds`` (e.g. ["pdf", "xlsx"]) upgrades document and
    structured-data signals the way a real attachment would: an attached
    spreadsheet claims structured-data analysis; an attached document
    with an analysis action claims document analysis.
    """
    kinds = [k.lower() for k in (attachment_kinds or [])]
    spreadsheet_attached = any(k in kinds for k in ("xlsx", "xls", "csv", "tsv"))
    for candidate in (
        _classify_math(message),
        _classify_code(message),
        _classify_translation(message),
        _classify_structured(message, spreadsheet_attached=spreadsheet_attached),
        _classify_document(message, attachments=kinds),
        _classify_research(message),
    ):
        if candidate is not None:
            if kinds and candidate.capability in (
                Capability.DOCUMENT_ANALYSIS,
                Capability.STRUCTURED_DATA_ANALYSIS,
            ):
                upgraded = [*candidate.signals, f"attachment:{kinds[0]}"]
                return Classification(candidate.capability, 0.95, tuple(upgraded))
            return candidate
    return Classification(Capability.GENERAL_CONVERSATION, 0.6, ("default",))
