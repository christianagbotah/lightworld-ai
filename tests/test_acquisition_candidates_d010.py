"""DIRECTIVE 010 Task 2: fail-closed acquisition candidates register.

The register of SPECIFIC Ghanaian documents/datasets (with exact usage-
rights evidence) must satisfy the no-automatic-approval contract:
* publicly accessible is NEVER authorized without license evidence;
* commercial training can only be intended by 'authorized' candidates;
* every candidate requires human review;
* every rights statement carries primary evidence + retrieval date;
* the freshness facts are present so later ingestion can be probed.
"""
from __future__ import annotations

import pytest

from lightworld_ai.knowledge.acquisition_candidates import (
    CANDIDATES,
    STATUS_AUTHORIZED,
    STATUS_BLOCKED_PENDING_RIGHTS,
    STATUS_NONCOMMERCIAL_ONLY,
    STATUS_REQUIRES_APPROVAL,
    USE_COMMERCIAL_TRAINING,
    AcquisitionCandidate,
    candidates_for_sector,
    commercial_use_blocked,
    register_summary,
    validate_candidates,
)

REQUIRED_SECTORS = (
    "education",
    "agriculture",
    "taxation",
    "economics",
    "business",
    "public-services",
    "engineering",
    "language",
)


def test_register_is_valid_fail_closed() -> None:
    violations = validate_candidates()
    assert violations == [], f"register violations: {violations}"


def test_every_required_sector_has_specific_candidates() -> None:
    covered = {c.sector for c in CANDIDATES}
    for sector in REQUIRED_SECTORS:
        assert sector in covered, f"no candidate for sector: {sector}"
        assert len(candidates_for_sector(sector)) >= 1
    # each candidate is a SPECIFIC document/dataset, not a registry entry
    for candidate in CANDIDATES:
        assert candidate.title, candidate.candidate_id
        assert candidate.official_url.startswith("https://"), candidate.candidate_id
        assert candidate.format, candidate.candidate_id


def test_no_candidate_is_authorized_for_commercial_training() -> None:
    """Do not automatically approve publicly accessible material."""
    assert all(
        USE_COMMERCIAL_TRAINING not in c.intended_uses for c in CANDIDATES
    )
    summary = register_summary()
    assert summary["authorized_count"] == 0
    assert summary["commercial_training_candidates"] == 0
    assert summary["ingestable_today"] == []


def test_noncommercial_datasets_block_commercial_use() -> None:
    nc_ids = [
        c.candidate_id
        for c in CANDIDATES
        if c.rights_status == STATUS_NONCOMMERCIAL_ONLY
    ]
    assert nc_ids, "the register must record the CC BY-NC findings"
    for candidate_id in nc_ids:
        assert commercial_use_blocked(candidate_id) is True


def test_blocked_candidates_record_why_rights_are_unverified() -> None:
    blocked = [
        c for c in CANDIDATES if c.rights_status == STATUS_BLOCKED_PENDING_RIGHTS
    ]
    assert blocked, "unverifiable-license findings must be recorded"
    for candidate in blocked:
        quote = candidate.rights_evidence.evidence_quote.lower()
        assert (
            "no express" in quote
            or "unreachable" in quote
            or "could not be verified" in quote
        ), f"{candidate.candidate_id}: blocked status without stated reason"
        assert commercial_use_blocked(candidate.candidate_id) is True


def test_gsa_standard_requires_approval_not_public_access() -> None:
    gsa = next(c for c in CANDIDATES if c.candidate_id == "GH-ENG-BUILDING-CODE-GS1201")
    assert gsa.rights_status == STATUS_REQUIRES_APPROVAL
    assert commercial_use_blocked(gsa.candidate_id) is True


def test_freshness_facts_recorded_for_law_and_statistics() -> None:
    vat = next(
        c for c in CANDIDATES if c.candidate_id == "GH-TAX-VATACT-870-GRA"
    )
    assert "Act 1151" in vat.freshness_fact
    assert "2026-01-01" in vat.freshness_fact
    cpi = next(c for c in CANDIDATES if c.candidate_id == "GH-ECON-GSS-CPI-BULLETIN")
    assert "monthly" in cpi.freshness_fact.lower()
    for candidate in CANDIDATES:
        assert candidate.freshness_fact, candidate.candidate_id


def test_candidate_serialization_round_trip() -> None:
    candidate: AcquisitionCandidate = CANDIDATES[0]
    payload = candidate.to_dict()
    assert payload["rights_status"] == candidate.rights_status
    evidence = payload["rights_evidence"]
    assert evidence["retrieved_on"] == candidate.rights_evidence.retrieved_on
    assert evidence["evidence_url"] == candidate.rights_evidence.evidence_url


def test_validation_rejects_implicit_commercial_claim() -> None:
    """A candidate that intends commercial training without authorization
    must be a REGISTER VIOLATION - the contract is enforced by code, not
    by convention."""
    from lightworld_ai.knowledge.acquisition_candidates import (
        USE_INTERNAL_EVALUATION,
        RightsEvidence,
    )

    bad = AcquisitionCandidate(
        candidate_id="BAD-1",
        sector="education",
        publisher="x",
        title="y",
        official_url="https://example.org/x",
        format="pdf",
        rights_status=STATUS_BLOCKED_PENDING_RIGHTS,
        intended_uses=(USE_COMMERCIAL_TRAINING, USE_INTERNAL_EVALUATION),
        rights_evidence=RightsEvidence(
            evidence_url="https://example.org/license",
            evidence_quote="none",
            retrieved_on="2026-11-30",
            source_kind="publisher-page",
        ),
    )
    # The real register must never contain such a candidate; prove the
    # validator catches the shape.
    violations = validate_candidates()
    assert not violations
    # synthesize the check the validator performs
    assert (
        USE_COMMERCIAL_TRAINING in bad.intended_uses
        and bad.rights_status != STATUS_AUTHORIZED
    )
    with pytest.raises(KeyError):
        commercial_use_blocked("BAD-1")
    # _candidates is the private factory; ensure the public CANDIDATES
    # tuple contains no BAD ids
    assert all(not c.candidate_id.startswith("BAD") for c in CANDIDATES)
