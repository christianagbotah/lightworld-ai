"""DIRECTIVE 013 Task 1: Ghana National Knowledge Engine acquisition register.

The D013 register advances beyond the D010 frozen register with new
specific candidates across the required sectors. The fail-closed contract:

* every required sector has at least one specific candidate;
* every rights statement carries primary evidence + the retrieval date;
* only Common Voice Twi (CC0-1.0) is rights-authorized — a RIGHTS
  finding only; the platform ingestion workflow and corpus readiness
  gate still apply;
* WaxalNLP is BLOCKED pending rights (D013 correction 8): dataset-level
  dual license metadata does not establish per-subset terms; exact
  revision + subset-specific licenses must be pinned before any use;
* copyright-only footers (BoG, GHS, MoFA, SEC Ghana) are BLOCKED, never
  authorized: public accessibility is not a license;
* Ghanaian folklore requires National Folklore Board permission;
* nothing is fetched, ingested or trained on by this register.
"""
from __future__ import annotations

from lightworld_ai.knowledge.acquisition_candidates_d013 import (
    D013_ACQUISITION_DATE,
    D013_CANDIDATES,
    D013_REQUIRED_SECTORS,
    STATUS_AUTHORIZED,
    STATUS_BLOCKED_PENDING_RIGHTS,
    STATUS_NONCOMMERCIAL_ONLY,
    STATUS_REQUIRES_APPROVAL,
    USE_COMMERCIAL_TRAINING,
    d013_candidates_for_sector,
    d013_register_summary,
    validate_d013_candidates,
)


def test_d013_register_is_valid_fail_closed() -> None:
    violations = validate_d013_candidates()
    assert violations == [], f"D013 register violations: {violations}"


def test_every_required_d013_sector_has_candidates() -> None:
    for sector in D013_REQUIRED_SECTORS:
        matches = d013_candidates_for_sector(sector)
        assert matches, f"no D013 candidate for sector: {sector}"
    for candidate in D013_CANDIDATES:
        assert candidate.title, candidate.candidate_id
        assert candidate.official_url.startswith("https://"), candidate.candidate_id
        assert candidate.format, candidate.candidate_id
        assert candidate.freshness_fact, candidate.candidate_id


def test_public_accessibility_never_becomes_authorization() -> None:
    """Copyright-only footers and public-access statements are blocked."""
    blocked_publishers = {
        "GH-BANK-BOG-REGULATORY-PUBLICATIONS",
        "GH-HEALTH-GHS-RESOURCES-HUB",
        "GH-AGRI-MOFA-FEED-GHANA-PROGRAMME",
        "GH-GOV-MOFEP-BUDGET-2026",
        "GH-BANK-SEC-GH-DIRECTIVES",
        "GH-TRANSPORT-GPHA-TARIFFS-2022",
        "GH-MINING-MINCOM-LI-2176",
    }
    by_id = {c.candidate_id: c for c in D013_CANDIDATES}
    for candidate_id in blocked_publishers:
        assert by_id[candidate_id].rights_status == STATUS_BLOCKED_PENDING_RIGHTS


def test_only_common_voice_twi_is_rights_authorized() -> None:
    """D013 correction 8: WaxalNLP was downgraded from authorized — the
    dataset-level dual license does not establish per-subset terms."""
    summary = d013_register_summary()
    assert summary["rights_authorized"] == [
        "GH-LANG-COMMON-VOICE-TWI-27",
    ]
    for candidate in D013_CANDIDATES:
        if candidate.rights_status == STATUS_AUTHORIZED:
            # only language candidates with verified open licenses
            assert candidate.sector == "language", candidate.candidate_id
            assert USE_COMMERCIAL_TRAINING in candidate.intended_uses


def test_waxal_is_blocked_pending_subset_license_pinning() -> None:
    """D013 correction 8: subset-specific licenses + exact revision."""
    by_id = {c.candidate_id: c for c in D013_CANDIDATES}
    waxal = by_id["GH-LANG-WAXAL-NLP-SPEECH"]
    assert waxal.rights_status == STATUS_BLOCKED_PENDING_RIGHTS
    assert USE_COMMERCIAL_TRAINING not in waxal.intended_uses
    note = waxal.notes.lower()
    assert "subset" in note
    assert "pinned revision" in note
    fact = waxal.freshness_fact.lower()
    assert "revision hash" in fact or "exact revision" in fact
    assert "ewe_asr" in waxal.freshness_fact
    # the verbatim license line is preserved separately from the
    # researcher interpretation (D013 correction 7)
    assert waxal.rights_evidence.quote_kind == "verbatim"
    assert waxal.rights_evidence.evidence_quote.startswith("License:")
    assert "RESEARCHER INTERPRETATION" in waxal.rights_evidence.researcher_note


def test_authorized_rights_are_not_ingestion() -> None:
    """The summary intentionally does NOT expose an ingestable list."""
    summary = d013_register_summary()
    assert "ingestable" not in " ".join(str(k) for k in summary)
    assert "ingestable_today" not in summary


def test_common_voice_conditions_are_recorded() -> None:
    """CC0 authorization carries the dataset's binding conditions."""
    by_id = {c.candidate_id: c for c in D013_CANDIDATES}
    cv = by_id["GH-LANG-COMMON-VOICE-TWI-27"]
    note = cv.notes.lower()
    assert "forbidden" in note
    assert "re-hosting" in note or "re-sharing" in note
    assert "corpus readiness gate" in note


def test_folklore_requires_nfb_permission() -> None:
    by_id = {c.candidate_id: c for c in D013_CANDIDATES}
    folklore = by_id["GH-TOURISM-FOLKLORE-NFB"]
    assert folklore.rights_status == STATUS_REQUIRES_APPROVAL
    assert "national folklore board" in folklore.notes.lower()


def test_parliament_terms_are_noncommercial() -> None:
    by_id = {c.candidate_id: c for c in D013_CANDIDATES}
    parliament = by_id["GH-GOV-PARLIAMENT-SITE-CONTENT"]
    assert parliament.rights_status == STATUS_NONCOMMERCIAL_ONLY
    assert "non-commercial" in parliament.rights_evidence.evidence_quote.lower()


def test_gss_microdata_terms_are_restrictive() -> None:
    by_id = {c.candidate_id: c for c in D013_CANDIDATES}
    gss = by_id["GH-ECON-GSS-MICRODATA-PUBLIC-USE-FILES"]
    assert gss.rights_status == STATUS_NONCOMMERCIAL_ONLY
    quote = gss.rights_evidence.evidence_quote.lower()
    assert "research and statistical purposes only" in quote
    assert "not be redistributed or sold" in quote


def test_data_gov_gh_remains_blocked_after_retry() -> None:
    by_id = {c.candidate_id: c for c in D013_CANDIDATES}
    datagov = by_id["GH-PS-DATAGOV-LICENSE-RETRY"]
    assert datagov.rights_status == STATUS_BLOCKED_PENDING_RIGHTS
    assert "unreachable" in datagov.rights_evidence.evidence_quote.lower()


def test_license_unspecified_models_are_blocked() -> None:
    by_id = {c.candidate_id: c for c in D013_CANDIDATES}
    for candidate_id in ("GH-LANG-QWEN3-ASR-GHANA", "GH-LANG-GHANA-AUDIODIT-TTS"):
        assert by_id[candidate_id].rights_status == STATUS_BLOCKED_PENDING_RIGHTS


def test_evidence_dates_are_pinned_to_the_research_wave() -> None:
    for candidate in D013_CANDIDATES:
        assert candidate.rights_evidence.retrieved_on == D013_ACQUISITION_DATE


def test_status_distribution_is_recorded_and_totals_reconcile() -> None:
    """D013 correction 7: status totals must reconcile mechanically."""
    summary = d013_register_summary()
    by_status = summary["by_status"]
    assert by_status[STATUS_BLOCKED_PENDING_RIGHTS] >= 10
    assert by_status[STATUS_NONCOMMERCIAL_ONLY] >= 3
    assert by_status[STATUS_REQUIRES_APPROVAL] >= 3
    assert by_status[STATUS_AUTHORIZED] == 1
    assert summary["total"] == len(D013_CANDIDATES)
    assert sum(by_status.values()) == summary["total"]


def test_verbatim_quotes_are_distinguished_from_researcher_notes() -> None:
    """D013 correction 7: every evidence entry declares its quote kind;
    researcher interpretations live in researcher_note, never silently
    inside the publisher quote."""
    allowed = {"verbatim", "mixed", "researcher-paraphrase"}
    for candidate in D013_CANDIDATES:
        ev = candidate.rights_evidence
        assert ev.quote_kind in allowed, candidate.candidate_id
        if ev.quote_kind == "verbatim":
            assert ev.evidence_quote
        if ev.quote_kind == "researcher-paraphrase":
            assert "no verbatim publisher text" in ev.evidence_quote
            assert ev.researcher_note
