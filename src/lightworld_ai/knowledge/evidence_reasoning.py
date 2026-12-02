"""Evidence-grounded reasoning layer (DIRECTIVE 013 Task 2).

The D008/D012 retrieval stack already provides: hybrid permission-checked
retrieval, deterministic rerank with freshness decay, document provenance,
numeric-divergence conflict detection, claim-level citation validation and
injection screening. This module implements the REMAINING capabilities
the directive names, without weakening any existing gate:

* **Effective-date and superseded-document awareness** — extract
  effective dates from passage text ("effective 2026-01-01", "shall
  take effect from June 1, 2022", "takes effect 1 January 2026") and
  mark a passage as superseded ONLY where INSTRUMENT IDENTITY is
  established: the two passages share instrument-specific vocabulary
  beyond generic legal boilerplate AND the newer passage either carries
  explicit supersession language ("repeals", "supersedes", "replaces",
  "amends") or shares the same instrument-title family. A newer
  effective date and divergent numbers ALONE never establish legal
  supersession (they may be unrelated instruments or unrelated
  measures). The marking is an advisory flag, never a silent drop and
  never a verdict on which value is right. A superseding instrument
  must also be IN FORCE: a future effective date cannot supersede
  anything yet.
  Date components are excluded from the numeric-divergence set so
  quoted effective/publication dates can never mask a genuine value
  conflict, and percent-word values ("11.5 percent") are normalised
  so the same value phrased two ways is not a false conflict.
* **Currency horizon** — a passage that states an explicit effective
  date older than the currency horizon (10 years before its source
  refresh date) is treated as currency-stale on its own: without a
  newer confirming passage the engine refuses to state its value as
  current (fail-closed withholding, never an invented update).
* **Passage selection** — a selection stage that removes
  stale/superseded passages, removes sub-threshold relevance passages
  and enforces source diversity, recording the REASON every rejected
  passage was dropped.
* **Multi-document reasoning** — synthesis of a shared-context finding
  across MULTIPLE documents: the shared terms and each document's
  numbers, so an answer can be built from several passages at once
  with per-document attribution.
* **Missing-information detection** — detect that the question requires
  a numeric fact (rate/price/fee/amount) or a named entity that the
  retrieved evidence does not contain, BEFORE any answer is generated.
  Query terms are matched acronym-aware for well-known Ghanaian
  administrative abbreviations (VAT → value added tax, GRA → Ghana
  Revenue Authority, ...), so relevance is not missed just because
  the passage spells the institution out.
* **Safe refusal** — an answerability decision that refuses honestly
  (with the named reason) when there is no permitted evidence, when
  evidence conflicts unresolved, when every passage is superseded, or
  when required information is missing.

The layer is deterministic and offline (no LLM is involved in the
verification itself, so an LLM's own confidence is never used as proof).
Every function takes plain ``RetrievedChunk`` objects, so it composes
with the existing pipeline.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date

from lightworld_ai.gateway.base import RetrievedChunk
from lightworld_ai.knowledge.retrieval import tokenize

# ----------------------------------------------------------------------
# Generic legal vocabulary vs instrument-specific identity (D013
# correction 4): shared presence of generic terms is NOT evidence that
# two passages discuss the same instrument.
# ----------------------------------------------------------------------

_GENERIC_INSTRUMENT_TERMS = frozenset(
    {
        "act", "law", "laws", "the", "and", "of", "for", "to", "with",
        "under", "pursuant", "authority", "section", "sections",
        "regulation", "regulations", "ghana", "republic", "government",
        "minister", "ministry", "commission", "effective", "shall",
        "levy", "tax", "rate", "rates", "fee", "fees", "value",
        "payment", "annual", "percentage", "service", "national",
        "public", "notice", "gazette", "office", "made", "given",
        "provide", "provides", "specified", "including", "per",
    }
)

# Explicit supersession/repeal language that, appearing in the NEWER
# passage, is direct evidence the newer instrument replaces the older.
_SUPERSESSION_CUES = (
    "repeal", "repeals", "repealed", "revoke", "revokes", "revoked",
    "supersede", "supersedes", "superseded", "replace", "replaces",
    "replaced", "amend", "amends", "amended", "in lieu of",
)


def _instrument_specific(terms: set[str]) -> set[str]:
    """Terms identifying a SPECIFIC instrument/subject, not generic
    legal boilerplate shared by any two instruments."""
    return terms - _GENERIC_INSTRUMENT_TERMS


def _title_tokens(chunk: RetrievedChunk) -> set[str]:
    """Instrument-identifying tokens of the passage's source title."""
    return _instrument_specific(set(tokenize(chunk.source.title)))


def _same_instrument_family(a: RetrievedChunk, b: RetrievedChunk) -> bool:
    """Both source titles name the same instrument family (e.g.
    "Value Added Tax Act 870" vs "Value Added Tax (Amendment) Schedule"
    share the instrument-specific token "vat")."""
    return bool(_title_tokens(a) & _title_tokens(b))


def _has_supersession_cue(text: str) -> bool:
    lowered = text.lower()
    return any(cue in lowered for cue in _SUPERSESSION_CUES)


# ----------------------------------------------------------------------
# Effective-date extraction
# ----------------------------------------------------------------------

_MONTHS = {
    "january": 1, "february": 2, "march": 3, "april": 4, "may": 5,
    "june": 6, "july": 7, "august": 8, "september": 9, "october": 10,
    "november": 11, "december": 12,
}

_ISO_DATE = re.compile(r"(20\d{2})-(\d{2})-(\d{2})")
_LONG_DATE = re.compile(
    r"(\d{1,2})\s+(" + "|".join(_MONTHS) + r")\.?,?\s+(20\d{2})",
    re.IGNORECASE,
)
_REVERSED_LONG_DATE = re.compile(
    r"(" + "|".join(_MONTHS) + r")\.?\s+(\d{1,2}),?\s+(20\d{2})",
    re.IGNORECASE,
)

# Month-name lookup normalises case ("June" and "june" are the same month).

_EFFECTIVE_CUES = (
    "effective",
    "takes effect",
    "take effect",
    "in force from",
    "commences",
    "comes into force",
)


def extract_effective_dates(text: str) -> list[date]:
    """Extract effective-date expressions from passage text.

    Recognized: ISO dates (2026-01-01), long dates (1 January 2026) and
    reversed long dates (January 1, 2026) that appear near an effective
    cue within the same sentence. A bare date with no effective cue is
    NOT an effective date (it may just be a publication date).
    """
    found: list[date] = []
    for sentence in re.split(r"(?<=[.!?])\s+", text):
        lowered = sentence.lower()
        if not any(cue in lowered for cue in _EFFECTIVE_CUES):
            continue
        for match in _ISO_DATE.finditer(sentence):
            found.append(date(int(match.group(1)), int(match.group(2)), int(match.group(3))))
        for match in _LONG_DATE.finditer(sentence):
            found.append(
                date(
                    int(match.group(3)),
                    _MONTHS[match.group(2).lower()],
                    int(match.group(1)),
                )
            )
        for match in _REVERSED_LONG_DATE.finditer(sentence):
            found.append(
                date(
                    int(match.group(3)),
                    _MONTHS[match.group(1).lower()],
                    int(match.group(2)),
                )
            )
    return sorted(set(found))


@dataclass(frozen=True)
class Supersession:
    """One passage superseded by a newer passage on a shared context."""

    subject: str  # first shared term that anchors the context
    effective_date_newer: date | None
    superseding_source: str
    superseded_source: str
    superseded_chunk_id: int
    superseding_chunk_id: int

    def to_dict(self) -> dict[str, object]:
        return {
            "subject": self.subject,
            "effective_date_newer": (
                self.effective_date_newer.isoformat()
                if self.effective_date_newer
                else ""
            ),
            "superseding_source": self.superseding_source,
            "superseded_source": self.superseded_source,
            "superseded_chunk_id": self.superseded_chunk_id,
            "superseding_chunk_id": self.superseding_chunk_id,
            "note": (
                "advisory only: the older effective date is marked "
                "superseded; the engine never decides which value is "
                "correct without human review"
            ),
        }


_PERCENT_WORD = re.compile(
    r"(\d+(?:\.\d+)?)\s*(?:percent|per\s+cent)\b", re.IGNORECASE
)


def _strip_dates(text: str) -> str:
    """Remove date expressions so their components never enter the
    numeric set: quoting two different effective dates must not be
    mistaken for value agreement (shared "01") or value conflict."""
    cleaned = _ISO_DATE.sub(" ", text)
    cleaned = _LONG_DATE.sub(" ", cleaned)
    cleaned = _REVERSED_LONG_DATE.sub(" ", cleaned)
    return cleaned


def _chunk_numbers(text: str) -> set[str]:
    """Numeric values in a passage, date components excluded.

    "N percent" / "N per cent" is normalised to "N%" so the same
    value written two ways compares equal across sources instead of
    producing a phantom divergence."""
    normalised = _PERCENT_WORD.sub(r"\1%", text)
    return set(re.findall(r"\d+(?:\.\d+)?%?", _strip_dates(normalised)))


def _first_effective_date(chunk: RetrievedChunk) -> date | None:
    dates = extract_effective_dates(chunk.content)
    return dates[0] if dates else None


def detect_supersessions(chunks: list[RetrievedChunk]) -> list[Supersession]:
    """Mark cross-source supersession where INSTRUMENT IDENTITY is proven.

    D013 correction 4 (hardened contract — a supersession is asserted
    only when ALL of the following hold):

    1. cross-source pair with shared context AND disjoint numbers
       (numeric divergence, same signal the conflict detector uses);
    2. one passage's effective date is strictly OLDER than the other's;
    3. the superseding passage is IN FORCE (its effective date is not
       in the future — a not-yet-effective instrument supersedes
       nothing);
    4. INSTRUMENT IDENTITY: the passages share at least TWO
       instrument-SPECIFIC content terms (shared generic legal
       vocabulary alone is never sufficient), AND the newer passage
       either carries explicit supersession/repeal language OR the two
       source titles name the same instrument family.

    Divergent numbers with a newer date but NO instrument identity are
    NOT a supersession — they are surfaced as ordinary conflicting
    evidence (never silently resolved) or as unrelated evidence.
    """
    supersessions: list[Supersession] = []
    today = date.today()
    tokenized = [set(tokenize(c.content)) for c in chunks]
    numbers = [_chunk_numbers(c.content) for c in chunks]
    effective = [_first_effective_date(c) for c in chunks]
    for i in range(len(chunks)):
        for j in range(len(chunks)):
            if i == j or chunks[i].source_id == chunks[j].source_id:
                continue
            shared = tokenized[i] & tokenized[j]
            if len(shared) < 2:
                continue
            if not numbers[i] or not numbers[j] or (numbers[i] & numbers[j]):
                continue  # no numeric divergence
            old, new = effective[i], effective[j]
            if old is None or new is None:
                continue
            if old >= new:
                continue  # not strictly older: no supersession
            if new > today:
                continue  # superseding instrument not yet in force
            specific_shared = _instrument_specific(shared)
            if len(specific_shared) < 2:
                # fewer than two instrument-SPECIFIC shared terms: the
                # shared vocabulary is (mostly) generic legal boilerplate
                # and the passages may be unrelated instruments or
                # unrelated measures
                continue
            if not (
                _has_supersession_cue(chunks[j].content)
                or _same_instrument_family(chunks[i], chunks[j])
            ):
                # newer date + divergent numbers alone do NOT establish
                # that one instrument legally supersedes another
                continue
            supersessions.append(
                Supersession(
                    subject=sorted(specific_shared)[0],
                    effective_date_newer=new,
                    superseding_source=chunks[j].source_id,
                    superseded_source=chunks[i].source_id,
                    superseded_chunk_id=chunks[i].chunk_id,
                    superseding_chunk_id=chunks[j].chunk_id,
                )
            )
    return supersessions


def superseded_chunk_ids(supersessions: list[Supersession]) -> set[int]:
    return {s.superseded_chunk_id for s in supersessions}


# ----------------------------------------------------------------------
# Passage selection
# ----------------------------------------------------------------------

_MIN_TERM_OVERLAP = 0.18

# Well-known Ghanaian administrative abbreviations. A query term is
# covered when the passage contains the literal token OR every token of
# the spelled-out expansion (deterministic, no fuzzy guessing).
_ACRONYM_EXPANSIONS: dict[str, tuple[str, ...]] = {
    "vat": ("value", "added", "tax"),
    "gra": ("ghana", "revenue", "authority"),
    "gss": ("ghana", "statistical", "service"),
    "nia": ("national", "identification", "authority"),
    "ssnit": ("social", "security", "national", "insurance", "trust"),
}


def _term_covered(term: str, passage_terms: set[str]) -> bool:
    if term in passage_terms:
        return True
    expansion = _ACRONYM_EXPANSIONS.get(term)
    if expansion is None:
        return False
    return all(t in passage_terms for t in expansion)


@dataclass(frozen=True)
class PassageSelection:
    """Result of selecting passages for answer synthesis."""

    selected: list[RetrievedChunk]
    rejected: list[tuple[int, str]]  # (chunk_id, reason)
    supersessions: list[Supersession] = field(default_factory=list)

    @property
    def selected_ids(self) -> list[int]:
        return [c.chunk_id for c in self.selected]

    def to_dict(self) -> dict[str, object]:
        return {
            "selected": self.selected_ids,
            "rejected": [
                {"chunk_id": chunk_id, "reason": reason}
                for chunk_id, reason in self.rejected
            ],
            "supersessions": [s.to_dict() for s in self.supersessions],
        }


def _query_coverage(query: str, chunk: RetrievedChunk) -> float:
    """Fraction of query content terms present in the passage,
    acronym-aware (VAT counts as covered by a "Value Added Tax"
    passage)."""
    query_terms = set(tokenize(query))
    if not query_terms:
        return 0.0
    passage_terms = set(tokenize(chunk.content))
    covered = sum(1 for t in query_terms if _term_covered(t, passage_terms))
    return covered / len(query_terms)


_CURRENCY_HORIZON_DAYS = 10 * 365


def _refresh_date(chunk: RetrievedChunk) -> date | None:
    match = re.match(r"(\d{4})-(\d{2})-(\d{2})", chunk.source.refreshed_at)
    if not match:
        return None
    return date(int(match.group(1)), int(match.group(2)), int(match.group(3)))


def _currency_stale(chunk: RetrievedChunk) -> bool:
    """True when the passage states an explicit effective date older
    than the currency horizon relative to its own source refresh date.

    refresh is NOT enactment — this never claims the value is wrong;
    it only marks that, without a newer confirming passage, a value
    this explicitly dated may no longer be current and must not be
    stated as such (fail-closed)."""
    effective = _first_effective_date(chunk)
    refreshed = _refresh_date(chunk)
    if effective is None or refreshed is None:
        return False
    return (refreshed - effective).days > _CURRENCY_HORIZON_DAYS


def select_passages(
    query: str,
    chunks: list[RetrievedChunk],
    *,
    max_passages: int = 4,
    require_source_diversity: bool = True,
) -> PassageSelection:
    """Select passages for synthesis with recorded reasons for every drop.

    Deterministic order: (coverage desc, score desc, chunk_id asc).
    Rejection reasons are always recorded — nothing is silently dropped.
    """
    if not chunks:
        return PassageSelection(selected=[], rejected=[], supersessions=[])

    supersessions = detect_supersessions(chunks)
    stale_ids = superseded_chunk_ids(supersessions)
    rejections: list[tuple[int, str]] = []

    ranked = sorted(
        chunks,
        key=lambda c: (-_query_coverage(query, c), -c.score, c.chunk_id),
    )

    kept: list[RetrievedChunk] = []
    seen_sources: set[str] = set()
    for chunk in ranked:
        if chunk.chunk_id in stale_ids:
            rejections.append((chunk.chunk_id, "superseded-by-newer-effective-date"))
            continue
        if _currency_stale(chunk):
            rejections.append((chunk.chunk_id, "older-than-currency-horizon"))
            continue
        coverage = _query_coverage(query, chunk)
        if coverage < _MIN_TERM_OVERLAP:
            rejections.append(
                (chunk.chunk_id, "below-minimum-query-term-coverage")
            )
            continue
        if (
            require_source_diversity
            and chunk.source_id in seen_sources
            and len({c.source_id for c in kept}) < len(
                {c.source_id for c in chunks if c.chunk_id not in stale_ids}
            )
        ):
            # a passage from a source we already kept is deprioritized
            # while unseen sources remain (multi-document reasoning
            # needs more than one document when one exists)
            rejections.append(
                (chunk.chunk_id, "source-diversity-deprioritized")
            )
            continue
        if len(kept) >= max_passages:
            rejections.append((chunk.chunk_id, "max-passage-budget"))
            continue
        kept.append(chunk)
        seen_sources.add(chunk.source_id)

    return PassageSelection(
        selected=kept, rejected=rejections, supersessions=supersessions
    )


# ----------------------------------------------------------------------
# Multi-document synthesis
# ----------------------------------------------------------------------


@dataclass(frozen=True)
class SynthesizedFinding:
    """A shared-context finding grounded in MULTIPLE documents."""

    shared_terms: tuple[str, ...]
    documents: tuple[str, ...]
    per_document_values: dict[str, tuple[str, ...]]
    chunk_ids: tuple[int, ...]

    def to_dict(self) -> dict[str, object]:
        return {
            "shared_terms": list(self.shared_terms),
            "documents": list(self.documents),
            "per_document_values": {
                source: list(values)
                for source, values in self.per_document_values.items()
            },
            "chunk_ids": list(self.chunk_ids),
        }


def synthesize_findings(
    chunks: list[RetrievedChunk], *, min_documents: int = 2
) -> list[SynthesizedFinding]:
    """Group passages that discuss a shared context across documents.

    A finding is emitted only when at least ``min_documents`` DISTINCT
    sources share enough context terms — the precondition for a
    multi-document (not single-passage) answer. Each finding records
    every document's own numbers, so divergent values are visible
    instead of silently averaged.
    """
    findings: list[SynthesizedFinding] = []
    tokenized = [set(tokenize(c.content)) for c in chunks]
    used = set()
    for i in range(len(chunks)):
        if i in used:
            continue
        group = [i]
        for j in range(i + 1, len(chunks)):
            if chunks[j].source_id == chunks[i].source_id:
                continue
            if _jaccard(tokenized[i], tokenized[j]) >= 0.15:
                group.append(j)
        if len({chunks[k].source_id for k in group}) >= min_documents:
            shared_terms = set(tokenized[group[0]])
            for k in group[1:]:
                shared_terms &= tokenized[k]
            documents = sorted({chunks[k].source_id for k in group})
            per_document_values: dict[str, tuple[str, ...]] = {}
            for k in group:
                values = tuple(sorted(_chunk_numbers(chunks[k].content)))
                if values:
                    per_document_values.setdefault(
                        chunks[k].source_id, values
                    )
            findings.append(
                SynthesizedFinding(
                    shared_terms=tuple(sorted(shared_terms))[:8],
                    documents=tuple(documents),
                    per_document_values=per_document_values,
                    chunk_ids=tuple(chunks[k].chunk_id for k in group),
                )
            )
            used.update(group)
    return findings


def _jaccard(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


# ----------------------------------------------------------------------
# Missing-information detection
# ----------------------------------------------------------------------

_VALUE_WORDS = (
    "rate", "price", "fee", "cost", "amount", "levy", "tax", "tariff",
    "percentage", "percent", "salary", "wage", "charge", "value",
    "budget", "deficit", "inflation", "growth", "exchange",
)
_ENTITY_QUESTION_WORDS = ("who", "what", "when", "which", "where", "how many")


@dataclass(frozen=True)
class MissingInformation:
    """One named gap between what the question needs and the evidence."""

    kind: str  # numeric-fact | no-relevant-evidence
    needed: str
    available: str

    def to_dict(self) -> dict[str, object]:
        return {
            "kind": self.kind,
            "needed": self.needed,
            "available": self.available,
        }


def _discriminative_terms(
    query: str, chunks: list[RetrievedChunk]
) -> set[str]:
    """Query terms that actually discriminate within the retrieved set.

    Repeated-template filtering (same principle as the conflict
    detector's): with at least three retrieved passages, a term present
    in 80 percent or more of them (publisher boilerplate, fixture
    disclaimers, footers) carries no context discrimination. Counting
    such a term as a relevance hit would let a question that shares
    ONLY template vocabulary with the passages clear the relevance
    threshold and get an invented answer. With fewer than three
    passages there is no distributional evidence to identify a
    template, so nothing is filtered. An empty result (the question
    consists entirely of template vocabulary) is returned as empty and
    the caller treats it as zero coverage (fail-closed).
    """
    query_terms = set(tokenize(query))
    if len(chunks) < 3:
        return query_terms
    document_frequency: dict[str, int] = {}
    for chunk in chunks:
        for term in set(tokenize(chunk.content)):
            document_frequency[term] = document_frequency.get(term, 0) + 1
    boilerplate = {
        term
        for term, count in document_frequency.items()
        if count >= 0.8 * len(chunks)
    }
    return query_terms - boilerplate


def _coverage_over(query_terms: set[str], chunk: RetrievedChunk) -> float:
    if not query_terms:
        return 0.0
    passage_terms = set(tokenize(chunk.content))
    covered = sum(1 for t in query_terms if _term_covered(t, passage_terms))
    return covered / len(query_terms)


def detect_missing_information(
    query: str, chunks: list[RetrievedChunk]
) -> list[MissingInformation]:
    """Detect required-but-absent information BEFORE answering.

    * numeric-fact: the question asks for a value (rate/price/fee/...)
      and none of the retrieved passages contains any number in the
      query's context — the answer would need to invent the value.
    * no-relevant-evidence: an entity question whose query terms have
      no meaningful overlap with any passage. Relevance is measured on
      discriminative terms only (see _discriminative_terms).
    """
    lowered = query.lower()
    missing: list[MissingInformation] = []
    if not chunks:
        return [
            MissingInformation(
                kind="no-relevant-evidence",
                needed="any permitted approved passage for this question",
                available="no retrieved passages",
            )
        ]
    discriminative = _discriminative_terms(query, chunks)
    best_coverage = max(
        (_coverage_over(discriminative, chunk) for chunk in chunks),
        default=0.0,
    )
    if best_coverage < _MIN_TERM_OVERLAP:
        missing.append(
            MissingInformation(
                kind="no-relevant-evidence",
                needed="a passage covering the question's terms "
                f"(best discriminative coverage {best_coverage:.2f})",
                available="no passage shares enough question terms",
            )
        )
    # D013 Task 6 correction: value-word detection must match on WORD
    # boundaries, not substrings — "tax" must not fire inside
    # "taxpayers", "value" inside "valuable". Tokenize once.
    query_tokens = set(tokenize(query))
    needs_value = any(word in query_tokens for word in _VALUE_WORDS) or any(
        w in lowered for w in ("how much", "how many", "how long", "how old")
    )
    if needs_value:
        relevant = [
            c
            for c in chunks
            if _coverage_over(discriminative, c) >= _MIN_TERM_OVERLAP
        ]
        has_numbers = any(_chunk_numbers(c.content) for c in relevant)
        if relevant and not has_numbers:
            missing.append(
                MissingInformation(
                    kind="numeric-fact",
                    needed="the specific value the question asks for "
                    "(rate/price/fee/amount)",
                    available="relevant passages contain no numbers",
                )
            )
    return missing


# ----------------------------------------------------------------------
# Answerability decision + safe refusal
# ----------------------------------------------------------------------


@dataclass(frozen=True)
class AnswerDecision:
    """Whether the question may be answered from the evidence, honestly."""

    answerable: bool
    refusal_reason: str  # empty when answerable
    used_chunk_ids: tuple[int, ...]
    conflicts_present: int
    superseded_present: bool
    missing_information: tuple[MissingInformation, ...]

    def to_dict(self) -> dict[str, object]:
        return {
            "answerable": self.answerable,
            "refusal_reason": self.refusal_reason,
            "used_chunk_ids": list(self.used_chunk_ids),
            "conflicts_present": self.conflicts_present,
            "superseded_present": self.superseded_present,
            "missing_information": [
                m.to_dict() for m in self.missing_information
            ],
        }


def decide_answerability(
    query: str,
    chunks: list[RetrievedChunk],
    *,
    conflicts: int | None = None,
) -> AnswerDecision:
    """Decide answerability with fail-closed precedence.

    D013 corrections applied to the precedence:

    * missing information is measured against the CURRENT evidence only
      (passages already rejected as superseded or currency-stale never
      satisfy an information need);
    * an empty VALID passage selection REFUSES — the answerability
      fallback that returned all retrieved chunk ids when selection
      produced nothing is removed; an answer may never be grounded on
      evidence the selection stage itself rejected.

    Precedence (each refusal names its exact reason):
    1. no permitted evidence at all → refuse;
    2. unresolved conflicting evidence → refuse (conflicts are
       surfaced, never silently resolved);
    3. every passage superseded or currency-stale → refuse;
    4. required information missing against the current evidence
       (numeric fact absent / no relevant passage) → refuse;
    5. passage selection over the current evidence yields nothing
       → refuse (no fallback to rejected passages);
    6. otherwise answerable from the selected passages only.
    """
    if not chunks:
        return AnswerDecision(
            answerable=False,
            refusal_reason=(
                "No approved, retrieval-permitted evidence exists for "
                "this question; answering would require inventing facts."
            ),
            used_chunk_ids=(),
            conflicts_present=0,
            superseded_present=False,
            missing_information=tuple(detect_missing_information(query, chunks)),
        )
    if conflicts is None:
        from lightworld_ai.knowledge.advanced import detect_conflicts

        conflicts = len(detect_conflicts(chunks))
    supersessions = detect_supersessions(chunks)
    stale_ids = superseded_chunk_ids(supersessions)

    # D013 correction 3: the CURRENT evidence is everything not
    # superseded and not currency-stale. Missing information is
    # detected against THIS set only — a stale or superseded passage
    # must never be counted as making required information "available".
    current: list[RetrievedChunk] = [
        c
        for c in chunks
        if c.chunk_id not in stale_ids and not _currency_stale(c)
    ]
    missing = detect_missing_information(query, current)

    if conflicts:
        return AnswerDecision(
            answerable=False,
            refusal_reason=(
                f"Retrieved evidence conflicts ({conflicts} pair(s) of "
                "divergent numeric values across sources). Conflicting "
                "evidence must be reviewed before any value is stated."
            ),
            used_chunk_ids=(),
            conflicts_present=conflicts,
            superseded_present=bool(stale_ids) or any(
                _currency_stale(c) for c in chunks
            ),
            missing_information=tuple(missing),
        )
    if not current:
        return AnswerDecision(
            answerable=False,
            refusal_reason=(
                "All retrieved passages are superseded by documents with "
                "newer effective dates or state values explicitly dated "
                "beyond the currency horizon; citing them would misstate "
                "the current position."
            ),
            used_chunk_ids=(),
            conflicts_present=0,
            superseded_present=True,
            missing_information=tuple(missing),
        )
    blocking = [m for m in missing if m.kind == "no-relevant-evidence"]
    if blocking:
        return AnswerDecision(
            answerable=False,
            refusal_reason=(
                "No retrieved passage covers this question's terms; "
                "reliable evidence is insufficient to answer."
            ),
            used_chunk_ids=(),
            conflicts_present=0,
            superseded_present=bool(stale_ids),
            missing_information=tuple(missing),
        )
    numeric_gaps = [m for m in missing if m.kind == "numeric-fact"]
    if numeric_gaps:
        return AnswerDecision(
            answerable=False,
            refusal_reason=(
                "The question asks for a specific value but the current "
                "retrieved passages do not contain it; refusing rather "
                "than inventing a number."
            ),
            used_chunk_ids=(),
            conflicts_present=0,
            superseded_present=bool(stale_ids),
            missing_information=tuple(missing),
        )
    # Selection runs over the CURRENT evidence only: superseded and
    # currency-stale passages are never selected.
    selection = select_passages(query, current)
    if not selection.selected:
        # D013 correction 2: an empty valid selection REFUSES. There is
        # NO fallback to the full retrieved set — an answer grounded on
        # evidence the selection stage rejected would defeat the gate.
        return AnswerDecision(
            answerable=False,
            refusal_reason=(
                "Passage selection produced no valid current passages for "
                "this question (all candidates were rejected as stale, "
                "superseded or below the relevance threshold); refusing "
                "rather than grounding an answer on rejected evidence."
            ),
            used_chunk_ids=(),
            conflicts_present=0,
            superseded_present=bool(stale_ids),
            missing_information=tuple(missing),
        )
    return AnswerDecision(
        answerable=True,
        refusal_reason="",
        used_chunk_ids=tuple(selection.selected_ids),
        conflicts_present=0,
        superseded_present=bool(stale_ids),
        missing_information=tuple(missing),
    )


def safe_refusal_message(decision: AnswerDecision) -> str:
    """The honest refusal text; empty for an answerable decision."""
    if decision.answerable:
        return ""
    return (
        "I cannot answer this reliably. " + decision.refusal_reason
    )


__all__ = [
    "AnswerDecision",
    "MissingInformation",
    "PassageSelection",
    "Supersession",
    "SynthesizedFinding",
    "decide_answerability",
    "detect_missing_information",
    "detect_supersessions",
    "extract_effective_dates",
    "safe_refusal_message",
    "select_passages",
    "superseded_chunk_ids",
    "synthesize_findings",
]
