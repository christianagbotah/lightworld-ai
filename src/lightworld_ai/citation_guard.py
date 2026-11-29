"""Citation and grounding integrity guard (P0-C corrections).

Enforced invariants, for EVERY provider (deterministic offline and external):

  1. Grounding is NEVER inferred from the mere existence of retrieved context.
     The final ``grounded`` verdict is computed here from EVIDENCE SUPPORT:
     the answer must contain supported sentences drawn verbatim from approved
     retrieved passages. A provider's self-reported grounded flag is advisory
     only and can only DOWNGRADE, never upgrade, the verdict.
  2. Citation identifiers are validated against the approved retrieved
     passages: a citation whose source_id is not among the retrieved chunks,
     whose metadata does not match the registry metadata, or whose excerpt is
     not drawn from the retrieved chunk content is dropped and reported as a
     violation.
  3. Evidence-support check: every content sentence of the answer must either
     come verbatim from a retrieved passage or be one of the fixed framing
     sentences emitted by the platform itself ("Based on approved sources:",
     the synthetic-data caution, the abstention template). Any unsupported
     sentence is a violation; with violations the answer is NOT grounded.
  4. Synthetic material must be clearly identified: if any cited passage is
     synthetic, the answer must contain the synthetic caution sentence.
  5. Abstention: no supported sentences -> not grounded, citations dropped.

The guard is pure (no DB access): it operates on the retrieved chunks that
the permission-checked retriever already produced.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from lightworld_ai.gateway.base import CitationEvent, RetrievedChunk
from lightworld_ai.text_contract import (
    ABSTENTION_TEMPLATE,
    GROUNDING_PREFIX,
    REPLACED_NOTICE,
    SYNTHETIC_CAUTION,
)

_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+")

# Platform-authored framing text allowed to appear in any answer without
# counting as an evidence claim (it is generator furniture, not content).
_ALLOWED_FRAGMENTS: tuple[str, ...] = (
    GROUNDING_PREFIX,
    SYNTHETIC_CAUTION,
    ABSTENTION_TEMPLATE,
    REPLACED_NOTICE,
)


def _normalize(text: str) -> str:
    collapsed = re.sub(r"\s+", " ", text.strip().lower())
    return collapsed


def _sentences(text: str) -> list[str]:
    return [s.strip() for s in _SENTENCE_SPLIT.split(text) if s.strip()]


@dataclass(frozen=True)
class GuardReport:
    """Outcome of the citation/grounding integrity check."""

    grounded: bool
    citations: list[CitationEvent]
    violations: list[str] = field(default_factory=list)
    supported_sentence_count: int = 0
    synthetic_used: bool = False


def validate_citations(
    citations: list[CitationEvent], retrieved: list[RetrievedChunk]
) -> tuple[list[CitationEvent], list[str]]:
    """Validate citation identifiers against the approved retrieved passages.

    Returns (kept_citations, violations). Kept citations are re-indexed from
    1 in original order. A citation is dropped when:
      * its source_id is not among the retrieved chunks (unapproved/fabricated);
      * its excerpt is not drawn from that chunk's content;
      * its metadata (title/publisher/url/license/synthetic flag/content
        version) does not match the retrieved registry metadata.
    """
    by_source: dict[str, list[RetrievedChunk]] = {}
    for chunk in retrieved:
        by_source.setdefault(chunk.source_id, []).append(chunk)

    kept: list[CitationEvent] = []
    violations: list[str] = []
    for citation in citations:
        source_chunks = by_source.get(citation.source_id, [])
        if not source_chunks:
            violations.append(
                f"citation source not among approved retrieved passages: {citation.source_id}"
            )
            continue
        source = source_chunks[0].source
        if citation.title != source.title:
            violations.append(f"citation title mismatch for {citation.source_id}")
            continue
        if citation.publisher != source.publisher:
            violations.append(f"citation publisher mismatch for {citation.source_id}")
            continue
        if citation.url != source.url:
            violations.append(f"citation url mismatch for {citation.source_id}")
            continue
        if citation.license_reference != source.license_reference:
            violations.append(f"citation license mismatch for {citation.source_id}")
            continue
        if citation.synthetic != source.synthetic:
            violations.append(f"citation synthetic flag mismatch for {citation.source_id}")
            continue
        if citation.content_version != source.content_version:
            violations.append(f"citation content version mismatch for {citation.source_id}")
            continue
        excerpt_sentences = [
            s for s in _sentences(citation.excerpt) if s.strip(" ,;:")
        ]
        normalized_contents = [_normalize(chunk.content) for chunk in source_chunks]
        supported_excerpt = excerpt_sentences and all(
            any(_normalize(s).strip() in content for content in normalized_contents)
            for s in excerpt_sentences
        )
        if not supported_excerpt:
            violations.append(
                f"citation excerpt not drawn from retrieved passage: {citation.source_id}"
            )
            continue
        kept.append(citation)
    reindexed = [
        CitationEvent(
            index=i,
            source_id=c.source_id,
            title=c.title,
            publisher=c.publisher,
            url=c.url,
            license_reference=c.license_reference,
            synthetic=c.synthetic,
            excerpt=c.excerpt,
            score=c.score,
            content_version=c.content_version,
            refreshed_at=c.refreshed_at,
        )
        for i, c in enumerate(kept, start=1)
    ]
    return reindexed, violations


def _strip_fragments(normalized_text: str) -> str:
    """Remove platform-authored framing fragments from a normalized answer.

    Framing is generator furniture, not evidence; anything left after removal
    must be supported verbatim by retrieved passages.
    """
    for fragment in _ALLOWED_FRAGMENTS:
        normalized_fragment = _normalize(fragment)
        if normalized_fragment:
            normalized_text = normalized_text.replace(normalized_fragment, " ")
    return normalized_text


def evidence_support(
    answer: str, retrieved: list[RetrievedChunk]
) -> tuple[int, list[str], bool]:
    """Count answer sentences supported verbatim by retrieved passages.

    Returns (supported_count, unsupported_sentences, synthetic_used).
    Platform framing fragments are stripped first; every residual sentence
    must appear verbatim (whitespace/case normalized) in at least one
    retrieved passage. Unsupported sentences are reported so the caller can
    treat them as integrity violations.
    """
    passage_text = _normalize(" ".join(chunk.content for chunk in retrieved))
    synthetic_used = any(chunk.source.synthetic for chunk in retrieved)

    residual = _strip_fragments(_normalize(answer))
    supported = 0
    unsupported: list[str] = []
    for sentence in _sentences(residual):
        if not sentence.strip(" ,;:"):
            continue
        if sentence.strip(" ,;:") in passage_text:
            supported += 1
        else:
            unsupported.append(sentence)
    return supported, unsupported, synthetic_used


def enforce(
    answer: str,
    provider_reported_grounded: bool,
    citations: list[CitationEvent],
    retrieved: list[RetrievedChunk],
    *,
    max_citations: int = 8,
    max_answer_chars: int = 6000,
) -> GuardReport:
    """Full P0-C/DIRECTIVE-004-C integrity check producing the final verdict.

    Final grounding requires ALL of:
      * at least one evidence-supported sentence in the answer;
      * every citation validated against the approved retrieved passages;
      * no unsupported content sentences;
      * the provider itself reporting grounded (advisory, cannot upgrade);
      * synthetic citations clearly labelled with the synthetic caution in
        the answer;
      * the answer within the bounded-output limit (max_answer_chars).
    """
    validated_citations, violations = validate_citations(citations, retrieved)
    if len(validated_citations) > max_citations:
        violations.append(
            f"citation count {len(validated_citations)} exceeds maximum {max_citations}"
        )
        validated_citations = validated_citations[:max_citations]

    if len(answer) > max_answer_chars:
        violations.append(
            f"answer length {len(answer)} exceeds bounded-output limit {max_answer_chars}"
        )

    supported, unsupported, synthetic_used = evidence_support(answer, retrieved)
    for sentence in unsupported:
        violations.append(f"answer sentence not supported by approved passages: {sentence[:80]}")

    cited_sources = {c.source_id for c in validated_citations}
    residual = _strip_fragments(_normalize(answer))
    residual_sentences = [s.strip(" ,;:") for s in _sentences(residual) if s.strip(" ,;:")]
    supporting_sources: set[str] = set()
    for chunk in retrieved:
        normalized_content = _normalize(chunk.content)
        if any(s and s in normalized_content for s in residual_sentences):
            supporting_sources.add(chunk.source_id)
    for source_id in sorted(supporting_sources - cited_sources):
        violations.append(f"supporting passage not cited: {source_id}")

    synthetic_cited = any(c.synthetic for c in validated_citations)
    if synthetic_cited:
        if _normalize(SYNTHETIC_CAUTION) not in _normalize(answer):
            violations.append("synthetic citation present without the synthetic caution label")

    grounded = (
        supported > 0
        and not unsupported
        and not violations
        and provider_reported_grounded
    )
    if not grounded:
        # Not grounded -> citations carry no validated grounding and are dropped.
        validated_citations = []
    return GuardReport(
        grounded=grounded,
        citations=validated_citations,
        violations=violations,
        supported_sentence_count=supported,
        synthetic_used=synthetic_used or synthetic_cited,
    )
