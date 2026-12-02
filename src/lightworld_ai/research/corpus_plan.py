"""Rights-cleared specialized training corpus preparation plan (DIRECTIVE 013 Task 4).

The first genuinely rights-cleared Ghanaian specialized training corpus
PREPARATION manifest. This module composes the D013 acquisition
register's verified rights findings into a machine-checked corpus plan:

* Every INCLUDED component must be a register candidate whose rights
  status is AUTHORIZED (verified from primary evidence on the research
  wave date) AND must pin its exact revision AND record its binding
  conditions verbatim.
* Every EXCLUDED candidate is named with the exact reason (blocked
  pending rights / non-commercial / requires approval / subset terms
  unpinned) — the exclusion list is derived mechanically from the
  register, never hand-written.
* The plan is a PREPARATION artifact only: it records
  ``training_schedulable=False`` until the adapter-corpus readiness
  gate (``assess_adapter_corpus_readiness``) passes on real ingested,
  reviewed data — preparing this plan authorizes NOTHING by itself.
* License-boundary honesty (D013 correction 8 discipline): a component
  with dataset-level license metadata but UNPINNED subset terms is NOT
  includable, exactly like the acquisition register.

Nothing is downloaded, ingested or trained by this module. It records
what MAY be assembled once the platform source-approval workflow
approves the source and the dispatch protocol fetches it.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from lightworld_ai.knowledge.acquisition_candidates_d013 import (
    D013_ACQUISITION_DATE,
    D013_CANDIDATES,
    STATUS_AUTHORIZED,
    STATUS_BLOCKED_PENDING_RIGHTS,
    STATUS_NONCOMMERCIAL_ONLY,
    STATUS_REQUIRES_APPROVAL,
)


@dataclass(frozen=True)
class CorpusComponent:
    """One rights-cleared component of the specialized training corpus."""

    candidate_id: str
    sector: str
    publisher: str
    license: str
    revision_pin_requirement: str
    binding_conditions: tuple[str, ...]
    permitted_uses: tuple[str, ...]

    def to_dict(self) -> dict[str, object]:
        return {
            "candidate_id": self.candidate_id,
            "sector": self.sector,
            "publisher": self.publisher,
            "license": self.license,
            "revision_pin_requirement": self.revision_pin_requirement,
            "binding_conditions": list(self.binding_conditions),
            "permitted_uses": list(self.permitted_uses),
        }


@dataclass(frozen=True)
class ExcludedCandidate:
    """One register candidate excluded from the corpus, with its reason."""

    candidate_id: str
    rights_status: str
    reason: str

    def to_dict(self) -> dict[str, object]:
        return {
            "candidate_id": self.candidate_id,
            "rights_status": self.rights_status,
            "reason": self.reason,
        }


@dataclass
class SpecializedCorpusPlan:
    """The machine-checked preparation plan (authorizes nothing)."""

    planned_at: str
    components: tuple[CorpusComponent, ...]
    excluded: tuple[ExcludedCandidate, ...] = field(default_factory=tuple)
    # Preparation is not authorization: training remains unschedulable
    # until the corpus readiness gate passes on ingested, reviewed data.
    training_schedulable: bool = False
    blockers: tuple[str, ...] = field(default_factory=tuple)

    def to_dict(self) -> dict[str, object]:
        return {
            "planned_at": self.planned_at,
            "components": [c.to_dict() for c in self.components],
            "excluded": [e.to_dict() for e in self.excluded],
            "training_schedulable": self.training_schedulable,
            "blockers": list(self.blockers),
            "capability_claimed": False,
        }


_EXCLUSION_REASONS = {
    STATUS_BLOCKED_PENDING_RIGHTS: (
        "rights not verified from primary evidence (or subset terms "
        "unpinned after D013 correction 8); nothing may be used"
    ),
    STATUS_NONCOMMERCIAL_ONLY: (
        "license permits non-commercial research only; commercial "
        "specialized training is refused without written permission"
    ),
    STATUS_REQUIRES_APPROVAL: (
        "requires publisher/board approval that has not been requested "
        "or granted; nothing may be used"
    ),
}


def build_specialized_corpus_plan() -> SpecializedCorpusPlan:
    """Compose the rights-cleared preparation plan from the register.

    Components are derived mechanically: ONLY rights-AUTHORIZED
    candidates with a recorded exact-revision pin and binding
    conditions are included; every other candidate is excluded with
    its named reason.
    """
    components: list[CorpusComponent] = []
    excluded: list[ExcludedCandidate] = []
    for candidate in D013_CANDIDATES:
        if candidate.rights_status == STATUS_AUTHORIZED:
            components.append(
                CorpusComponent(
                    candidate_id=candidate.candidate_id,
                    sector=candidate.sector,
                    publisher=candidate.publisher,
                    license=str(candidate.rights_evidence.evidence_quote),
                    revision_pin_requirement=candidate.freshness_fact,
                    binding_conditions=(
                        "platform source-approval workflow must approve "
                        "the source before ingestion",
                        "ingestion then passes through the permission-"
                        "checked acquisition pipeline",
                        "the adapter-corpus readiness gate must pass "
                        "(human content review, dataset integrity, "
                        "native-speaker-reviewed items) before any "
                        "training is scheduled",
                    ),
                    permitted_uses=tuple(candidate.intended_uses),
                )
            )
        else:
            excluded.append(
                ExcludedCandidate(
                    candidate_id=candidate.candidate_id,
                    rights_status=candidate.rights_status,
                    reason=_EXCLUSION_REASONS.get(
                        candidate.rights_status,
                        f"status {candidate.rights_status!r} is not "
                        "authorized",
                    ),
                )
            )
    blockers = [
        (
            "no component has been ingested: the platform source-approval "
            "workflow has not approved any source and the dispatch "
            "protocol has not fetched anything"
        ),
        (
            "the adapter-corpus readiness gate has not been assessed "
            "against any real ingested dataset (no human content review, "
            "no dataset manifests, no native-speaker-reviewed items)"
        ),
        (
            "Common Voice Twi is a small seed (0.36 validated hours as "
            "recorded on the 2026-12-02 revision): any real training plan "
            "must record corpus size alongside every result"
        ),
    ]
    return SpecializedCorpusPlan(
        planned_at=D013_ACQUISITION_DATE,
        components=tuple(components),
        excluded=tuple(excluded),
        training_schedulable=False,
        blockers=tuple(blockers),
    )


def validate_corpus_plan(plan: SpecializedCorpusPlan) -> list[str]:
    """Fail-closed validation of a preparation plan; empty list = OK."""
    violations: list[str] = []
    if not plan.components:
        violations.append("plan has no rights-cleared components")
    register = {c.candidate_id: c for c in D013_CANDIDATES}
    for component in plan.components:
        candidate = register.get(component.candidate_id)
        if candidate is None:
            violations.append(
                f"{component.candidate_id}: not in the D013 register"
            )
            continue
        if candidate.rights_status != STATUS_AUTHORIZED:
            violations.append(
                f"{component.candidate_id}: register status is "
                f"{candidate.rights_status!r}, not authorized"
            )
        if not component.revision_pin_requirement:
            violations.append(
                f"{component.candidate_id}: exact revision pin missing"
            )
        if "corpus readiness gate" not in " ".join(
            component.binding_conditions
        ):
            violations.append(
                f"{component.candidate_id}: binding conditions must "
                "record the corpus readiness gate"
            )
    # every non-authorized register candidate must appear in the
    # exclusion list (mechanically complete, never hand-curated)
    excluded_ids = {e.candidate_id for e in plan.excluded}
    for candidate in D013_CANDIDATES:
        if candidate.rights_status != STATUS_AUTHORIZED:
            if candidate.candidate_id not in excluded_ids:
                violations.append(
                    f"{candidate.candidate_id}: register candidate is not "
                    "authorized but is missing from the exclusion list"
                )
    if plan.training_schedulable:
        violations.append(
            "a preparation plan must never claim training_schedulable "
            "before the readiness gate passes on real ingested data"
        )
    if not plan.blockers:
        violations.append("plan must record its honest blockers")
    return violations


__all__ = [
    "CorpusComponent",
    "ExcludedCandidate",
    "SpecializedCorpusPlan",
    "build_specialized_corpus_plan",
    "validate_corpus_plan",
]
