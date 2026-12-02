"""DIRECTIVE 013 Task 4: rights-cleared specialized training corpus plan.

The plan composes the D013 register's verified rights findings into a
machine-checked preparation manifest. It authorizes NOTHING: training
stays unschedulable until the corpus readiness gate passes on real
ingested, reviewed data.
"""
from __future__ import annotations

from dataclasses import replace

from lightworld_ai.knowledge.acquisition_candidates_d013 import (
    D013_CANDIDATES,
    STATUS_AUTHORIZED,
    STATUS_NONCOMMERCIAL_ONLY,
)
from lightworld_ai.research.corpus_plan import (
    SpecializedCorpusPlan,
    build_specialized_corpus_plan,
    validate_corpus_plan,
)


def test_plan_includes_only_rights_authorized_components() -> None:
    plan = build_specialized_corpus_plan()
    assert validate_corpus_plan(plan) == []
    register = {c.candidate_id: c for c in D013_CANDIDATES}
    for component in plan.components:
        candidate = register[component.candidate_id]
        assert candidate.rights_status == STATUS_AUTHORIZED
    # today exactly one dataset is authorized: Common Voice Twi (CC0)
    assert [c.candidate_id for c in plan.components] == [
        "GH-LANG-COMMON-VOICE-TWI-27"
    ]


def test_plan_excludes_every_non_authorized_register_candidate() -> None:
    plan = build_specialized_corpus_plan()
    excluded_ids = {e.candidate_id for e in plan.excluded}
    for candidate in D013_CANDIDATES:
        if candidate.rights_status != STATUS_AUTHORIZED:
            assert candidate.candidate_id in excluded_ids
    # the D013-corrected WAXAL entry is excluded with the subset reason
    waxal = next(
        e for e in plan.excluded
        if e.candidate_id == "GH-LANG-WAXAL-NLP-SPEECH"
    )
    assert waxal.rights_status == "blocked-pending-rights"
    assert "subset terms unpinned" in waxal.reason


def test_plan_records_honest_blockers_and_never_schedules_training() -> None:
    plan = build_specialized_corpus_plan()
    assert plan.training_schedulable is False
    assert plan.blockers
    payload = plan.to_dict()
    assert payload["capability_claimed"] is False
    assert payload["training_schedulable"] is False
    assert any(
        "readiness gate" in blocker for blocker in payload["blockers"]
    )


def test_revision_pin_and_binding_conditions_are_recorded() -> None:
    plan = build_specialized_corpus_plan()
    for component in plan.components:
        assert component.revision_pin_requirement
        conditions = " ".join(component.binding_conditions)
        assert "source-approval workflow" in conditions
        assert "corpus readiness gate" in conditions


def test_plan_validation_fails_closed() -> None:
    plan = build_specialized_corpus_plan()
    # claiming schedulability is a violation
    bad = replace(plan, training_schedulable=True)
    violations = validate_corpus_plan(bad)
    assert any("never claim training_schedulable" in v for v in violations)
    # dropping the exclusion list entirely is a violation
    bad2 = replace(plan, excluded=())
    violations2 = validate_corpus_plan(bad2)
    assert any("missing from the exclusion list" in v for v in violations2)
    # removing blockers is a violation
    bad3 = replace(plan, blockers=())
    assert validate_corpus_plan(bad3)


def test_empty_component_plan_is_invalid() -> None:
    empty = SpecializedCorpusPlan(planned_at="2026-12-02", components=())
    violations = validate_corpus_plan(empty)
    assert any("no rights-cleared components" in v for v in violations)


def test_non_authorized_component_cannot_be_included() -> None:
    plan = build_specialized_corpus_plan()
    nc = next(
        c for c in D013_CANDIDATES
        if c.rights_status == STATUS_NONCOMMERCIAL_ONLY
    )
    component = next(iter(plan.components))
    smuggled = replace(
        component,
        candidate_id=nc.candidate_id,
        permitted_uses=("commercial-training",),
    )
    bad = replace(plan, components=(*plan.components, smuggled))
    violations = validate_corpus_plan(bad)
    assert any(
        "not authorized" in v and nc.candidate_id in v for v in violations
    )
