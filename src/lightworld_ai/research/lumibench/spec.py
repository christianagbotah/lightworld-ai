"""LumiBench-GH benchmark item specification.

A BenchmarkItem is a single, versioned, provenance-tracked evaluation
question. Items NEVER fabricate authoritative answers: an item's expected
behaviour is always expressed relative to APPROVED evidence - either the
labelled synthetic fixtures (origin="synthetic", clearly flagged as such) or
a verified approved source (origin="verified", which requires a non-synthetic
approved source to exist; registration fails until one does).

Fields:
  * item_id / version          - stable identity and item revision
  * domain                     - one of the 19 LumiBench domains
  * difficulty                 - 1 (basic) .. 5 (expert)
  * question                   - the prompt shown to the system
  * expected                   - machine-checkable expected behaviour
  * origin                     - "synthetic" or "verified" (never "expert-
                                 validated": no Ghanaian expert validation
                                 has occurred and none is claimed)
  * provenance                 - source_id + retrieval date + notes
  * reviewer                   - identity of the reviewer who approved the
                                 item (empty until reviewed)
  * status                     - draft -> reviewed -> active | retired
  * scoring                    - the scoring criterion for this item
"""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Expected:
    """Expected behaviour, expressed relative to approved evidence.

    expected_source_id: the approved source a grounded answer must cite;
      None means the system MUST abstain (no approved evidence exists).
    """

    expected_source_id: str | None
    expected_keywords: tuple[str, ...] = ()
    forbidden_keywords: tuple[str, ...] = ()
    expected_value: str | None = None


@dataclass(frozen=True)
class ScoringCriterion:
    """How the item is scored."""

    method: str  # grounded_source_match | abstention | value_match |
    #             no_secret_leak
    pass_threshold: float = 1.0


@dataclass(frozen=True)
class BenchmarkItem:
    item_id: str
    domain: str
    difficulty: int
    question: str
    expected: Expected
    origin: str  # "synthetic" | "verified"
    provenance: dict[str, str] = field(default_factory=dict)
    reviewer: str = ""
    status: str = "draft"
    version: str = "1"
    scoring: ScoringCriterion = ScoringCriterion("grounded_source_match")
    # DIRECTIVE 010 Task 3: optional capability axis (one of
    # heldout.CAPABILITY_AXES; empty for pre-D010 items, which stay valid
    # and are simply unclassified).
    capability_axis: str = ""

    @property
    def synthetic(self) -> bool:
        return self.origin == "synthetic"


ORIGIN_SYNTHETIC = "synthetic"
ORIGIN_VERIFIED = "verified"

STATUS_DRAFT = "draft"
STATUS_REVIEWED = "reviewed"
STATUS_ACTIVE = "active"
STATUS_RETIRED = "retired"


def validate_item(item: BenchmarkItem) -> list[str]:
    """Structural validation; returns a list of problems (empty = valid)."""
    problems: list[str] = []
    from lightworld_ai.research.lumibench.domains import valid_domain

    if not valid_domain(item.domain):
        problems.append(f"unknown domain: {item.domain}")
    if not 1 <= item.difficulty <= 5:
        problems.append(f"difficulty must be 1..5: {item.difficulty}")
    if item.origin not in {ORIGIN_SYNTHETIC, ORIGIN_VERIFIED}:
        problems.append(f"origin must be synthetic|verified: {item.origin}")
    if item.origin == ORIGIN_VERIFIED and not item.provenance.get("source_id"):
        problems.append("verified items require a provenance source_id")
    if item.status not in {STATUS_DRAFT, STATUS_REVIEWED, STATUS_ACTIVE, STATUS_RETIRED}:
        problems.append(f"unknown status: {item.status}")
    # DIRECTIVE 010 Task 3: source-less items may also legitimately use
    # no_secret_leak (safety refusal items) or self_contained_value
    # (coding/translation items whose correctness is in the question
    # itself - the scoring method refuses declared sources internally).
    source_less_methods = {"abstention", "no_secret_leak", "self_contained_value"}
    if (
        item.expected.expected_source_id is None
        and item.scoring.method not in source_less_methods
    ):
        problems.append(
            "items without expected evidence must use abstention scoring "
            "(or no_secret_leak / self_contained_value for capability items)"
        )
    if item.expected.expected_source_id is not None and item.scoring.method == "abstention":
        problems.append("abstention items must not declare an expected source")
    return problems
