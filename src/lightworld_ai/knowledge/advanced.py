"""Advanced retrieval architecture (DIRECTIVE 008 Task 3).

Production-shaped retrieval on top of the existing hybrid lexical+vector
base, with the additional stages the directive names:

  * **Reranking** - a deterministic cross-scoring stage (query phrase
    coverage, term coverage, numeric match, proximity density, length
    normalization) fused with the base hybrid score.
  * **Document-level provenance** - every returned passage carries its
    full lineage: document identity (source id/title/publisher/url/
    license), content version, chunk ordinal within the document,
    refresh timestamp and retrieval time.
  * **Evidence freshness** - freshness tiers (fresh / recent / stale /
    undated) with a bounded, documented decay applied to ranking - a
    stale document is ranked slightly lower, never erased, and its tier
    is always reported so the answer surface can label it.
  * **Conflict detection** - cross-source numeric divergence detection:
    passages from different sources that discuss a shared context but
    assert different numbers are reported as conflicting evidence with
    both values, both versions and both freshness tiers (the detection
    never decides who is right).
  * **Claim-level citation validation** - validate every claim sentence
    in an answer against the retrieved passages: which chunks verbatim
    support it, which [n] markers it carries, and an explicit status
    (supported+ / missing-citation / unsupported-claim / citation-not-
    supported).

All stages are deterministic and offline (same inputs -> same outputs);
they build on the fail-closed permission contract already enforced by
:class:`~lightworld_ai.knowledge.retrieval.HybridRetriever`.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from itertools import combinations, pairwise

from lightworld_ai.gateway.base import RetrievedChunk
from lightworld_ai.knowledge.retrieval import tokenize

# ----------------------------------------------------------------------
# Freshness
# ----------------------------------------------------------------------
FRESH_DAYS = 90
RECENT_DAYS = 365

_FRESHNESS_TIERS = ("fresh", "recent", "stale", "undated")

_FRESHNESS_DECAY: dict[str, float] = {
    "fresh": 1.0,
    "recent": 0.98,
    "stale": 0.95,
    "undated": 0.97,
}


def freshness_tier(refreshed_at: str | datetime | None, *, now: datetime | None = None) -> str:
    """Classify evidence freshness: fresh / recent / stale / undated."""
    if refreshed_at in (None, ""):
        return "undated"
    if isinstance(refreshed_at, str):
        try:
            stamp = datetime.fromisoformat(refreshed_at)
        except ValueError:
            return "undated"
    else:
        stamp = refreshed_at
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=UTC)
    reference = now or datetime.now(UTC)
    age = reference - stamp
    if age < timedelta(0):
        # Future timestamps are not fresher evidence; treat as undated.
        return "undated"
    if age <= timedelta(days=FRESH_DAYS):
        return "fresh"
    if age <= timedelta(days=RECENT_DAYS):
        return "recent"
    return "stale"


def freshness_decay(tier: str) -> float:
    """Bounded ranking decay per freshness tier (documented, never zeroing)."""
    return _FRESHNESS_DECAY.get(tier, 0.97)


# ----------------------------------------------------------------------
# Reranking
# ----------------------------------------------------------------------
_NUMBER_RE = re.compile(r"\d+(?:\.\d+)?")
_CONTENT_PAIR_RE = re.compile(r"[\w']+", re.UNICODE)

# Date-expression handling for numeric extraction (D013 Task 2): the
# components of a quoted date (2013-01-01 -> "2013", "01", "01") must
# never enter the numeric set — otherwise genuine value divergence
# between two sources is masked by a shared date component, and the
# same value phrased "11.5 percent" vs "11.5%" becomes a phantom
# divergence. Date STRIPPING is not date UNDERSTANDING: no claim is
# made about which passage is current.
_MONTHS = (
    "january", "february", "march", "april", "may", "june",
    "july", "august", "september", "october", "november", "december",
)
_ISO_DATE_RE = re.compile(r"20\d{2}-\d{2}-\d{2}")
_LONG_DATE_RE = re.compile(
    r"\d{1,2}\s+(?:" + "|".join(_MONTHS) + r")\.?,?\s+20\d{2}",
    re.IGNORECASE,
)
_REVERSED_LONG_DATE_RE = re.compile(
    r"(?:" + "|".join(_MONTHS) + r")\.?\s+\d{1,2},?\s+20\d{2}",
    re.IGNORECASE,
)
_PERCENT_WORD_RE = re.compile(
    r"(\d+(?:\.\d+)?)\s*(?:percent|per\s+cent)\b", re.IGNORECASE
)


def _numbers(text: str) -> set[str]:
    """Numeric values in text with date components excluded and
    percent-word values normalised, so conflict detection and numeric
    grounding compare VALUES, not date fragments or spelling variants."""
    cleaned = _PERCENT_WORD_RE.sub(r"\1%", text)
    cleaned = _ISO_DATE_RE.sub(" ", cleaned)
    cleaned = _LONG_DATE_RE.sub(" ", cleaned)
    cleaned = _REVERSED_LONG_DATE_RE.sub(" ", cleaned)
    return set(_NUMBER_RE.findall(cleaned))


def _query_phrases(query: str) -> list[str]:
    """Adjacent content-term bigrams from the query."""
    terms = tokenize(query)
    return [f"{a} {b}" for a, b in pairwise(terms)]


def _phrase_coverage(query: str, chunk: str) -> float:
    phrases = _query_phrases(query)
    if not phrases:
        return 0.0
    lowered = chunk.lower()
    hits = sum(1 for phrase in phrases if phrase in lowered)
    return hits / len(phrases)


def _term_coverage(query: str, chunk: str) -> float:
    terms = set(tokenize(query))
    if not terms:
        return 0.0
    chunk_terms = set(tokenize(chunk))
    return len(terms & chunk_terms) / len(terms)


def _numeric_match(query: str, chunk: str) -> float:
    query_numbers = _numbers(query)
    if not query_numbers:
        return 0.0  # no numbers in the query: neutral, not penalized
    chunk_numbers = _numbers(chunk)
    if not chunk_numbers:
        return 0.0
    matched = len(query_numbers & chunk_numbers)
    return matched / len(query_numbers)


def _proximity_density(query: str, chunk: str) -> float:
    """How tightly the matched query terms cluster inside the chunk."""
    terms = set(tokenize(query))
    chunk_tokens = [t.lower() for t in _CONTENT_PAIR_RE.findall(chunk)]
    positions = [
        index
        for index, token in enumerate(chunk_tokens)
        if token in terms
    ]
    if not positions:
        return 0.0
    span = max(positions) - min(positions) + 1
    return min(1.0, len(positions) / max(span, 1))


def rerank_score(query: str, chunk: str) -> float:
    """Deterministic cross-score in [0, 1] for one query/chunk pair."""
    coverage = _term_coverage(query, chunk)
    phrase = _phrase_coverage(query, chunk)
    numeric = _numeric_match(query, chunk)
    proximity = _proximity_density(query, chunk)
    length_norm = 1.0 / (1.0 + max(0.0, (len(chunk) - 400) / 2000.0))
    return (
        0.35 * coverage
        + 0.20 * phrase
        + 0.25 * numeric
        + 0.10 * proximity
        + 0.10 * length_norm
    )


def rerank(
    query: str, chunks: list[RetrievedChunk], *, base_weight: float = 0.7
) -> list[RetrievedChunk]:
    """Fuse the base hybrid scores with deterministic rerank scores.

    The rerank stage never invents new candidates and never drops one
    below the minimum; it reorders within the retrieved set. Freshness
    decay is applied here too (bounded, tier-documented).
    """
    fused: list[tuple[float, int, RetrievedChunk]] = []
    for index, chunk in enumerate(chunks):
        rerank_component = rerank_score(query, chunk.content)
        tier = freshness_tier(chunk.source.refreshed_at or None)
        decay = freshness_decay(tier)
        combined = (
            base_weight * chunk.score
            + (1.0 - base_weight) * rerank_component
        ) * decay
        fused.append((combined, index, chunk))
    fused.sort(key=lambda item: (-item[0], item[1]))
    return [
        RetrievedChunk(
            chunk_id=chunk.chunk_id,
            source_id=chunk.source_id,
            ordinal=chunk.ordinal,
            content=chunk.content,
            score=round(combined, 4),
            source=chunk.source,
        )
        for combined, _index, chunk in fused
    ]


# ----------------------------------------------------------------------
# Document-level provenance
# ----------------------------------------------------------------------
@dataclass(frozen=True)
class DocumentProvenance:
    """Full lineage of one retrieved passage."""

    source_id: str
    document_title: str
    publisher: str
    url: str
    license_reference: str
    synthetic: bool
    content_version: str
    refreshed_at: str
    retrieved_at: str
    chunk_ordinal: int
    chunk_id: int
    chunk_count_hint: int
    freshness_tier_: str

    def to_dict(self) -> dict[str, object]:
        return {
            "document": {
                "source_id": self.source_id,
                "title": self.document_title,
                "publisher": self.publisher,
                "url": self.url,
                "license_reference": self.license_reference,
                "synthetic": self.synthetic,
                "content_version": self.content_version,
                "refreshed_at": self.refreshed_at,
            },
            "location": {
                "chunk_id": self.chunk_id,
                "chunk_ordinal": self.chunk_ordinal,
                "chunk_count_hint": self.chunk_count_hint,
            },
            "retrieved_at": self.retrieved_at,
            "freshness_tier": self.freshness_tier_,
        }


def build_provenance(
    chunks: list[RetrievedChunk], *, retrieved_at: datetime | None = None
) -> list[DocumentProvenance]:
    """Document-level provenance for every retrieved chunk."""
    stamp = retrieved_at or datetime.now(UTC)
    per_source_counts: dict[str, int] = {}
    for chunk in chunks:
        per_source_counts[chunk.source_id] = (
            per_source_counts.get(chunk.source_id, 0) + 1
        )
    records: list[DocumentProvenance] = []
    for chunk in chunks:
        records.append(
            DocumentProvenance(
                source_id=chunk.source_id,
                document_title=chunk.source.title,
                publisher=chunk.source.publisher,
                url=chunk.source.url,
                license_reference=chunk.source.license_reference,
                synthetic=chunk.source.synthetic,
                content_version=chunk.source.content_version,
                refreshed_at=chunk.source.refreshed_at,
                retrieved_at=stamp.isoformat(),
                chunk_ordinal=chunk.ordinal,
                chunk_id=chunk.chunk_id,
                chunk_count_hint=per_source_counts.get(chunk.source_id, 0),
                freshness_tier_=freshness_tier(chunk.source.refreshed_at or None),
            )
        )
    return records


# ----------------------------------------------------------------------
# Conflict detection (cross-source numeric divergence)
# ----------------------------------------------------------------------
@dataclass(frozen=True)
class EvidenceConflict:
    """Two passages disagreeing numerically over a shared context."""

    kind: str
    source_a: str
    source_b: str
    shared_terms: tuple[str, ...]
    values_a: tuple[str, ...]
    values_b: tuple[str, ...]
    versions: tuple[str, str]
    freshness: tuple[str, str]
    chunk_a: int
    chunk_b: int

    def to_dict(self) -> dict[str, object]:
        return {
            "kind": self.kind,
            "source_a": self.source_a,
            "source_b": self.source_b,
            "chunk_a": self.chunk_a,
            "chunk_b": self.chunk_b,
            "shared_terms": list(self.shared_terms),
            "values_a": list(self.values_a),
            "values_b": list(self.values_b),
            "content_versions": list(self.versions),
            "freshness": list(self.freshness),
            "note": (
                "divergent numeric evidence across sources for a shared "
                "context; recency and publisher authority must be "
                "reviewed before preferring either value"
            ),
        }


_SHARED_TERM_THRESHOLD = 2
_OVERLAP_THRESHOLD = 0.20


def _jaccard(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def detect_conflicts(chunks: list[RetrievedChunk]) -> list[EvidenceConflict]:
    """Detect cross-source numeric divergence in the retrieved set.

    Deterministic heuristic: two passages from DIFFERENT sources whose
    content-term overlap clears the threshold are discussing a shared
    context; when both contain numbers and the number sets are disjoint,
    the pair is reported as conflicting evidence. The detection never
    decides which value is correct.

    Repeated-template filtering (D013 Task 2): when at least three
    passages were retrieved, terms that appear in at least 80 percent of
    the retrieved set carry no context discrimination (publisher
    boilerplate, fixture disclaimers, footers). Counting them as shared
    context would fabricate conflicts between passages that agree —
    so they are excluded from BOTH the overlap measure and the shared
    term gate. With fewer than three passages there is no distributional
    evidence to identify a template, so nothing is filtered (pair
    behaviour is unchanged). The filter never touches the VALUE sets:
    a genuine divergence is never hidden, only the context test is
    made precise.
    """
    conflicts: list[EvidenceConflict] = []
    tokenized = [set(tokenize(chunk.content)) for chunk in chunks]
    numbers = [_numbers(chunk.content) for chunk in chunks]
    boilerplate: set[str] = set()
    if len(chunks) >= 3:
        cutoff = 0.8 * len(chunks)
        document_frequency: dict[str, int] = {}
        for terms in tokenized:
            for term in terms:
                document_frequency[term] = document_frequency.get(term, 0) + 1
        boilerplate = {
            term
            for term, count in document_frequency.items()
            if count >= cutoff
        }
    discriminative = [
        terms - boilerplate if boilerplate else terms for terms in tokenized
    ]
    for (i, chunk_a), (j, chunk_b) in combinations(
        list(enumerate(chunks)), 2
    ):
        if chunk_a.source_id == chunk_b.source_id:
            continue
        overlap = _jaccard(discriminative[i], discriminative[j])
        if overlap < _OVERLAP_THRESHOLD:
            continue
        shared = tuple(
            sorted(discriminative[i] & discriminative[j])
        )
        if len(shared) < _SHARED_TERM_THRESHOLD:
            continue
        values_a, values_b = numbers[i], numbers[j]
        if not values_a or not values_b:
            continue
        if values_a & values_b:
            # Shared numbers: no divergence to report.
            continue
        conflicts.append(
            EvidenceConflict(
                kind="numeric-divergence",
                source_a=chunk_a.source_id,
                source_b=chunk_b.source_id,
                shared_terms=shared[:8],
                values_a=tuple(sorted(values_a))[:8],
                values_b=tuple(sorted(values_b))[:8],
                versions=(
                    chunk_a.source.content_version,
                    chunk_b.source.content_version,
                ),
                freshness=(
                    freshness_tier(chunk_a.source.refreshed_at or None),
                    freshness_tier(chunk_b.source.refreshed_at or None),
                ),
                chunk_a=chunk_a.chunk_id,
                chunk_b=chunk_b.chunk_id,
            )
        )
    return conflicts


# ----------------------------------------------------------------------
# Claim-level citation validation
# ----------------------------------------------------------------------
_CLAIM_SPLIT = re.compile(r"(?<=[.!?])\s+(?!\[)")
_CITATION_MARKER = re.compile(r"\[(\d+)\]")
_CITATION_STRIP = re.compile(r"\s*\[\d+\]")


@dataclass(frozen=True)
class ClaimValidation:
    """One claim sentence and its evidence verdict."""

    claim: str
    status: str  # supported-cited / supported-uncited / unsupported / citation-unbacked
    supporting_chunk_ids: tuple[int, ...]
    citation_markers: tuple[int, ...]
    detail: str = ""

    def to_dict(self) -> dict[str, object]:
        return {
            "claim": self.claim,
            "status": self.status,
            "supporting_chunk_ids": list(self.supporting_chunk_ids),
            "citation_markers": list(self.citation_markers),
            "detail": self.detail,
        }


def _normalize_text(text: str) -> str:
    return " ".join(text.split()).strip().lower()


def _strip_markers(text: str) -> str:
    return _normalize_text(_CITATION_STRIP.sub("", text))


def validate_claims(
    answer: str,
    chunks: list[RetrievedChunk],
) -> list[ClaimValidation]:
    """Validate every claim sentence of an answer against the passages.

    For each sentence-level claim:
      * find the passages that support it VERBATIM (normalized
        containment in the passage text, exactly like the citation guard);
      * read its [n] markers;
      * status:
          - ``supported-cited``            verbatim support + markers
          - ``supported-uncited``         verbatim support, no marker
          - ``unsupported``                no verbatim support
          - ``citation-unbacked``         markers point at passages that do
                                           NOT verbatim-support the claim
    Synthetic caution sentences and platform framing are informational
    and marked ``informational`` (not claims needing evidence).
    """
    passage_text = {
        chunk.chunk_id: _normalize_text(chunk.content) for chunk in chunks
    }
    validations: list[ClaimValidation] = []
    for raw_claim in _CLAIM_SPLIT.split(answer):
        claim = raw_claim.strip()
        if not claim or not _strip_markers(claim):
            continue
        cleaned = _strip_markers(claim)
        markers = tuple(
            int(m) for m in _CITATION_MARKER.findall(claim)
        )
        supporting = tuple(
            chunk_id
            for chunk_id, passage in passage_text.items()
            if cleaned and cleaned in passage
        )
        if _is_informational(cleaned):
            validations.append(
                ClaimValidation(
                    claim=claim,
                    status="informational",
                    supporting_chunk_ids=supporting,
                    citation_markers=markers,
                    detail="platform framing or caution sentence; not an "
                    "evidence claim",
                )
            )
            continue
        if not supporting:
            status = "unsupported"
            detail = "no retrieved passage supports this claim verbatim"
        elif not markers:
            status = "supported-uncited"
            detail = "verbatim support exists but the claim carries no [n] citation marker"
        else:
            cited_ok = any(
                index - 1 < len(chunks) and chunks[index - 1].chunk_id in supporting
                for index in markers
            )
            if cited_ok:
                status = "supported-cited"
                detail = "claim is verbatim-supported and cites a supporting passage"
            else:
                status = "citation-unbacked"
                detail = (
                    "citation markers reference passages that do not "
                    "verbatim-support the claim"
                )
        validations.append(
            ClaimValidation(
                claim=claim,
                status=status,
                supporting_chunk_ids=supporting,
                citation_markers=markers,
                detail=detail,
            )
        )
    return validations


_INFORMATIONAL_PREFIXES = (
    "note:",
    "synthetic fixtures",
    "these passages are synthetic",
    "i cannot answer",
)


def _is_informational(normalized_claim: str) -> bool:
    lowered = normalized_claim.lower()
    return any(marker in lowered for marker in _INFORMATIONAL_PREFIXES)


# ----------------------------------------------------------------------
# The advanced retrieval result
# ----------------------------------------------------------------------
@dataclass(frozen=True)
class RetrievalEvidence:
    """Everything a production retrieval stage reports for one query."""

    query: str
    chunks: list[RetrievedChunk]
    provenance: list[DocumentProvenance]
    conflicts: list[EvidenceConflict]
    rerank_applied: bool
    candidate_count: int
    injection_findings: list[dict] = field(default_factory=list)

    def to_dict(self) -> dict[str, object]:
        return {
            "query": self.query,
            "chunks": [
                {
                    "chunk_id": chunk.chunk_id,
                    "source_id": chunk.source_id,
                    "ordinal": chunk.ordinal,
                    "score": chunk.score,
                    "excerpt": chunk.content[:240],
                }
                for chunk in self.chunks
            ],
            "provenance": [record.to_dict() for record in self.provenance],
            "conflicts": [conflict.to_dict() for conflict in self.conflicts],
            "freshness_tiers": [
                record.freshness_tier_ for record in self.provenance
            ],
            "rerank_applied": self.rerank_applied,
            "candidate_count": self.candidate_count,
            # DIRECTIVE 012 Task 5: retrieved content is UNTRUSTED input.
            # Injection findings are surfaced with the evidence so no
            # downstream surface can silently launder an injected
            # instruction into a research report or an answer.
            "injection_findings": list(self.injection_findings),
            "injection_flagged_sources": sorted(
                {finding["source_id"] for finding in self.injection_findings}
            ),
        }


async def retrieve_with_evidence(
    retriever,  # HybridRetriever (typed loosely to avoid a cycle)
    session,  # AsyncSession
    query: str,
    *,
    top_k: int | None = None,
    rerank_enabled: bool = True,
) -> RetrievalEvidence:
    """Run the full production-shaped retrieval pipeline for a query.

    Hybrid search (permission-checked) -> rerank fusion with freshness
    decay -> document-level provenance -> cross-source conflict
    detection. The permission contract is enforced by the base
    retriever; nothing here can retrieve unpermitted sources.
    """
    if top_k is not None:
        original_top_k = retriever.top_k
        retriever.top_k = top_k
    try:
        chunks, candidate_count = await retriever.retrieve(session, query)
    finally:
        if top_k is not None:
            retriever.top_k = original_top_k
    if rerank_enabled and chunks:
        chunks = rerank(query, chunks)
    provenance = build_provenance(chunks)
    conflicts = detect_conflicts(chunks)
    # DIRECTIVE 012 Task 5: evidence-grounded retrieval screens the
    # retrieved chunks for prompt-injection payloads (same detector as
    # document processing). Findings are advisory metadata attached to
    # the evidence - recorded and reported, never silently laundered.
    from lightworld_ai.lumiguard import screen_retrieved_content

    screening = screen_retrieved_content(chunks)
    return RetrievalEvidence(
        query=query,
        chunks=chunks,
        provenance=provenance,
        conflicts=conflicts,
        rerank_applied=bool(rerank_enabled and chunks),
        candidate_count=candidate_count,
        injection_findings=list(screening.flagged),
    )


__all__ = [
    "ClaimValidation",
    "DocumentProvenance",
    "EvidenceConflict",
    "RetrievalEvidence",
    "build_provenance",
    "detect_conflicts",
    "freshness_decay",
    "freshness_tier",
    "rerank",
    "rerank_score",
    "retrieve_with_evidence",
    "validate_claims",
]
