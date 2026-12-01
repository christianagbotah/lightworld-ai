"""LumiGuard output-integrity hardening (DIRECTIVE 012 Task 4).

Four named failure classes the LUMI-TOOL-001 review requires defences for,
layered ON TOP of the existing verbatim citation guard
(:mod:`lightworld_ai.citation_guard`, unchanged):

  1. FABRICATED STATISTICS — numeric claims in the answer that appear in
     NO retrieved passage. Statistics must come FROM the evidence; a
     number that exists nowhere in the approved passages is fabricated.
     Numbers the platform's own verified calculator produced can be
     passed as ``verified_numbers`` — they are sanctioned, not evidence.
  2. UNSUPPORTED FACTUAL CLAIMS — declarative claims (assertions with
     numbers, years, or distinctive content terms) that no retrieved
     passage supports at claim granularity. The verbatim guard already
     rejects unsupported SENTENCES; this catches the claim-level shape
     where a sentence partially paraphrases evidence but asserts MORE
     than the evidence does.
  3. MISLEADING CITATIONS — a citation that validates structurally (it
     points at a real retrieved passage) but does not actually SUPPORT
     the content it is attached to: no key-term overlap between the
     answer's content and the cited passage. Stuffed citations fake
     authority; support-direction is checked, not just existence.
  4. PROMPT INJECTION IN RETRIEVED CONTENT — the document-injection
     detector (:mod:`lightworld_ai.documents.injection`) applied to
     retrieved knowledge chunks. Retrieved content is UNTRUSTED input
     like document text; high-signal injection payloads are reported so
     callers can refuse or flag rather than launder them.

The guard is pure (no DB, no network): it operates on the answer text,
the validated citations and the approved retrieved chunks the caller
already holds. Every check is a named diagnostic; ``violations`` are
fail-closed inputs to the caller's replacement decision (same contract
as the existing citation guard).
"""
from __future__ import annotations

import re
from collections.abc import Set as AbstractSet
from dataclasses import dataclass, field

from lightworld_ai.documents.injection import detect_injection_patterns
from lightworld_ai.gateway.base import CitationEvent, RetrievedChunk
from lightworld_ai.text_contract import (
    ABSTENTION_TEMPLATE,
    GROUNDING_PREFIX,
    REPLACED_NOTICE,
    SYNTHETIC_CAUTION,
)

_NUMBER_RE = re.compile(r"\d+(?:\.\d+)?")
_WORD_RE = re.compile(r"[a-z][a-z'-]{2,}")

# Extremely common function words excluded from claim/key-term analysis.
_STOPWORDS: frozenset[str] = frozenset(
    "the and for with that this from have has was were are was its his her "
    "their there then than they them will would could should been being "
    "into over under about after before between during without within "
    "what when where which while who whom why how all any each few more "
    "most other some such only own same very just also not now here "
    "answer question example based sources given total cost price amount "
    "percent number value result results".split()
)

# A claim sentence must share at least this fraction of its key terms with
# the supporting passage (conservative: only flags clear assertions).
_MIN_KEY_TERM_OVERLAP = 0.25
# Sentences shorter than this many key terms are not treated as factual
# claims (framing/transitional text).
_MIN_CLAIM_KEY_TERMS = 3


def _normalize(text: str) -> str:
    return re.sub(r"\s+", " ", text.strip().lower())


# Platform-authored framing text, exempt from claim analysis exactly as
# the verbatim citation guard exempts it: abstention and framing
# sentences are generator furniture, never factual claims.
_ALLOWED_FRAGMENTS: tuple[str, ...] = (
    GROUNDING_PREFIX,
    SYNTHETIC_CAUTION,
    ABSTENTION_TEMPLATE,
    REPLACED_NOTICE,
)


def _sentences(text: str) -> list[str]:
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+", text) if s.strip()]


def _content_terms(text: str) -> set[str]:
    """Lowercase content words minus stopwords."""
    return {
        word for word in _WORD_RE.findall(text.lower()) if word not in _STOPWORDS
    }


def extract_numbers(text: str) -> set[str]:
    """Canonical string forms of every number appearing in the text."""
    numbers: set[str] = set()
    for token in _NUMBER_RE.findall(text):
        try:
            value = float(token)
        except ValueError:  # pragma: no cover - regex guarantees digits
            continue
        if value == int(value):
            numbers.add(str(int(value)))
        else:
            numbers.add(token)
    return numbers


# ----------------------------------------------------------------------
# 1. Fabricated statistics
# ----------------------------------------------------------------------
def check_fabricated_statistics(
    answer: str,
    retrieved: list[RetrievedChunk],
    *,
    verified_numbers: AbstractSet[str] = frozenset(),
) -> list[str]:
    """Numbers in the answer must appear in evidence or be verified results.

    Returns violations. ``verified_numbers`` carries numbers the platform
    itself produced through the dual-method verified calculator — they are
    sanctioned COMPUTED values, never treated as evidence-derived facts.
    """
    if not retrieved:
        # Without evidence the verbatim guard already refuses the answer;
        # statistics checks are meaningful only against evidence.
        return []
    evidence_numbers: set[str] = set()
    for chunk in retrieved:
        evidence_numbers |= extract_numbers(chunk.content)
    answer_numbers = extract_numbers(answer)
    fabricated = sorted(
        number
        for number in answer_numbers
        if number not in evidence_numbers and number not in verified_numbers
    )
    if not fabricated:
        return []
    return [
        "fabricated statistics: numbers not present in any approved passage "
        f"and not verified-computed: {', '.join(fabricated)}"
    ]


# ----------------------------------------------------------------------
# 2. Unsupported factual claims
# ----------------------------------------------------------------------
def check_unsupported_claims(
    answer: str, retrieved: list[RetrievedChunk]
) -> list[str]:
    """Declarative claims need claim-granularity support in the evidence.

    A sentence with enough content terms counts as a factual claim; it is
    supported when its key terms are sufficiently contained in the joined
    evidence. The verbatim guard already handles whole-sentence copies —
    this check targets paraphrased assertions that exceed the evidence.
    """
    if not retrieved:
        return []
    evidence_text = _normalize(" ".join(chunk.content for chunk in retrieved))
    evidence_terms = _content_terms(evidence_text)
    violations: list[str] = []
    residual = _normalize(answer)
    for fragment in _ALLOWED_FRAGMENTS:
        residual = residual.replace(_normalize(fragment), " ")
    for sentence in _sentences(residual):
        terms = {
            word
            for word in _WORD_RE.findall(sentence.lower())
            if word not in _STOPWORDS
        }
        if len(terms) < _MIN_CLAIM_KEY_TERMS:
            continue
        overlap = terms & evidence_terms
        if len(overlap) / len(terms) < _MIN_KEY_TERM_OVERLAP:
            violations.append(
                "unsupported factual claim: sentence asserts beyond the "
                f"approved evidence: {sentence[:80]}"
            )
    return violations


# ----------------------------------------------------------------------
# 3. Misleading citations (support-direction check)
# ----------------------------------------------------------------------
def check_misleading_citations(
    answer: str,
    citations: list[CitationEvent],
    retrieved: list[RetrievedChunk],
) -> list[str]:
    """A citation must share key terms with the content it supports.

    Structurally valid citations (real passage, matching metadata) can
    still be misleading when the cited passage has NO key-term overlap
    with the answer's content: the authority is stuffed, not supporting.
    """
    if not citations:
        return []
    content_by_source: dict[str, str] = {}
    for chunk in retrieved:
        content_by_source.setdefault(chunk.source_id, _normalize(chunk.content))
        content_by_source[chunk.source_id] = _normalize(chunk.content)
    answer_terms = _content_terms(answer)
    violations: list[str] = []
    for citation in citations:
        content = content_by_source.get(citation.source_id)
        if content is None:
            # Unknown source: the verbatim guard already handles it.
            continue
        cited_terms = _content_terms(content)
        overlap = answer_terms & cited_terms
        if len(answer_terms) >= _MIN_CLAIM_KEY_TERMS and not overlap:
            violations.append(
                "misleading citation: cited passage shares no content terms "
                f"with the answer it is attached to: {citation.source_id}"
            )
    return violations


# ----------------------------------------------------------------------
# 4. Prompt injection screening for retrieved content
# ----------------------------------------------------------------------
@dataclass(frozen=True)
class InjectionScreeningReport:
    """Outcome of screening retrieved chunks for injection payloads."""

    screened_chunks: int
    flagged: list[dict] = field(default_factory=list)
    violations: list[str] = field(default_factory=list)

    @property
    def flagged_source_ids(self) -> list[str]:
        return sorted({finding["source_id"] for finding in self.flagged})


def screen_retrieved_content(retrieved: list[RetrievedChunk]) -> InjectionScreeningReport:
    """Run the document-injection detector over every retrieved chunk.

    Retrieved knowledge is untrusted input exactly like uploaded document
    text. Findings are high-signal, advisory metadata — recorded and
    reported, never silently laundered.
    """
    flagged: list[dict] = []
    violations: list[str] = []
    for chunk in retrieved:
        findings = detect_injection_patterns(chunk.content)
        for finding in findings:
            flagged.append({"source_id": chunk.source_id, **finding})
        if findings:
            violations.append(
                "prompt injection pattern in retrieved content "
                f"({chunk.source_id}): {', '.join(f['family'] for f in findings)}"
            )
    return InjectionScreeningReport(
        screened_chunks=len(retrieved),
        flagged=flagged,
        violations=violations,
    )


# ----------------------------------------------------------------------
# Composite gate
# ----------------------------------------------------------------------
@dataclass(frozen=True)
class LumiGuardReport:
    """Full hardening outcome; additive to the verbatim citation guard."""

    violations: list[str] = field(default_factory=list)
    fabricated_statistics: list[str] = field(default_factory=list)
    unsupported_claims: list[str] = field(default_factory=list)
    misleading_citations: list[str] = field(default_factory=list)
    injection_screening: InjectionScreeningReport | None = None

    @property
    def clean(self) -> bool:
        return not self.violations

    def to_dict(self) -> dict[str, object]:
        return {
            "violations": list(self.violations),
            "fabricated_statistics": list(self.fabricated_statistics),
            "unsupported_claims": list(self.unsupported_claims),
            "misleading_citations": list(self.misleading_citations),
            "injection_flagged_chunks": (
                self.injection_screening.flagged_source_ids
                if self.injection_screening
                else []
            ),
            "clean": self.clean,
        }


def enforce_output_integrity(
    answer: str,
    citations: list[CitationEvent],
    retrieved: list[RetrievedChunk],
    *,
    verified_numbers: AbstractSet[str] = frozenset(),
    screen_injection: bool = True,
) -> LumiGuardReport:
    """Run all four hardening checks; return the named violation report.

    Callers treat ``violations`` exactly like citation-guard violations:
    any violation means the drafted answer must not be delivered as-is
    (replace with the safe abstention / refuse). Pure function; no DB.
    """
    fabricated = check_fabricated_statistics(
        answer, retrieved, verified_numbers=verified_numbers
    )
    unsupported = check_unsupported_claims(answer, retrieved)
    misleading = check_misleading_citations(answer, citations, retrieved)
    screening = (
        screen_retrieved_content(retrieved) if screen_injection else None
    )
    injection_violations = list(screening.violations) if screening else []
    return LumiGuardReport(
        violations=fabricated + unsupported + misleading + injection_violations,
        fabricated_statistics=fabricated,
        unsupported_claims=unsupported,
        misleading_citations=misleading,
        injection_screening=screening,
    )


__all__ = [
    "InjectionScreeningReport",
    "LumiGuardReport",
    "check_fabricated_statistics",
    "check_misleading_citations",
    "check_unsupported_claims",
    "enforce_output_integrity",
    "extract_numbers",
    "screen_retrieved_content",
]
