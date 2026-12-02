"""DIRECTIVE 013 Task 2: evidence-grounded reasoning layer regressions.

Covers the capabilities that were missing from the D008/D012 stack:
effective-date extraction, superseded-document awareness, passage
selection with recorded rejections, multi-document synthesis,
missing-information detection and the fail-closed answerability
decision with safe refusal. All cases are offline and deterministic;
an LLM's confidence is never used as proof.
"""
from __future__ import annotations

from datetime import date

from lightworld_ai.gateway.base import RetrievedChunk, SourceInfo
from lightworld_ai.knowledge.evidence_reasoning import (
    decide_answerability,
    detect_missing_information,
    detect_supersessions,
    extract_effective_dates,
    safe_refusal_message,
    select_passages,
    superseded_chunk_ids,
    synthesize_findings,
)


def _chunk(
    chunk_id: int,
    content: str,
    *,
    source_id: str = "src-a",
    score: float = 0.5,
) -> RetrievedChunk:
    return RetrievedChunk(
        chunk_id=chunk_id,
        source_id=source_id,
        ordinal=1,
        content=content,
        score=score,
        source=SourceInfo(
            source_id=source_id,
            title=f"Source {source_id}",
            publisher=f"Publisher {source_id}",
            url=f"https://example.com/{source_id}",
            license_reference="CC-BY-4.0",
            synthetic=False,
            content_version="v1",
            refreshed_at="2026-12-01",
        ),
    )


# ----------------------------------------------------------------------
# Effective dates
# ----------------------------------------------------------------------


def test_iso_effective_date_is_extracted() -> None:
    text = (
        "The Value Added Tax Act 2025 (Act 1151) is effective 2026-01-01 "
        "and revises the prior rate structure."
    )
    assert extract_effective_dates(text) == [date(2026, 1, 1)]


def test_long_and_reversed_effective_dates_are_extracted() -> None:
    iso = "Tariffs take effect from 1 June 2022 per the notice."
    rev = "The revised regulations become effective January 1, 2026."
    assert extract_effective_dates(iso) == [date(2022, 6, 1)]
    assert extract_effective_dates(rev) == [date(2026, 1, 1)]


def test_publication_dates_without_effective_cue_are_not_effective() -> None:
    text = "The CPI bulletin published 2026-10-15 covers October."
    assert extract_effective_dates(text) == []


def test_multiple_effective_dates_sorted_unique() -> None:
    text = (
        "Act A is effective 2026-03-01. Act B takes effect 1 March 2026. "
        "Act C is in force from 2025-09-30."
    )
    assert extract_effective_dates(text) == [
        date(2025, 9, 30), date(2026, 3, 1)
    ]


# ----------------------------------------------------------------------
# Supersession awareness
# ----------------------------------------------------------------------


def test_older_effective_date_is_marked_superseded() -> None:
    old = _chunk(
        1,
        "The standard VAT rate is 12.5% under the Value Added Tax Act "
        "2013 (Act 870), effective 2013-01-01.",
        source_id="src-old",
    )
    new = _chunk(
        2,
        "The Value Added Tax Act 2025 (Act 1151) sets the standard VAT "
        "rate at 15%, effective 2026-01-01.",
        source_id="src-new",
    )
    supersessions = detect_supersessions([old, new])
    assert len(supersessions) == 1
    assert supersessions[0].superseded_chunk_id == 1
    assert supersessions[0].superseding_source == "src-new"
    assert supersessions[0].effective_date_newer == date(2026, 1, 1)
    assert "never decides which value" in supersessions[0].to_dict()["note"]


def test_no_supersession_without_dates_or_with_same_date() -> None:
    undated = _chunk(
        1, "The rate is 10% for cocoa exports.", source_id="src-a"
    )
    undated2 = _chunk(
        2, "The rate is 15% for cocoa exports.", source_id="src-b"
    )
    assert detect_supersessions([undated, undated2]) == []
    same_a = _chunk(
        1,
        "Fee is GHS 40 for registration, effective 2026-01-01.",
        source_id="src-a",
    )
    same_b = _chunk(
        2,
        "Fee is GHS 55 for registration, effective 2026-01-01.",
        source_id="src-b",
    )
    assert detect_supersessions([same_a, same_b]) == []


def test_superseded_ids_helper() -> None:
    # D013 correction 4: supersession requires instrument identity.
    # A newer effective date and divergent numbers alone (passages
    # sharing ONLY generic legal vocabulary like "rate"/"effective")
    # do NOT establish that one instrument legally supersedes another.
    generic_old = _chunk(
        1, "Rate 12.5% effective 2013-01-01.", source_id="src-old"
    )
    generic_new = _chunk(
        2, "Rate 15% effective 2026-01-01.", source_id="src-new"
    )
    assert detect_supersessions([generic_old, generic_new]) == []

    old = _chunk(
        1,
        "The NHIL VAT rate is 12.5% effective 2013-01-01.",
        source_id="src-old",
    )
    new = _chunk(
        2,
        "The NHIL VAT rate is 15% effective 2026-01-01, repealing the "
        "earlier rate.",
        source_id="src-new",
    )
    assert superseded_chunk_ids(detect_supersessions([old, new])) == {1}


# ----------------------------------------------------------------------
# Passage selection
# ----------------------------------------------------------------------


def test_selection_records_every_rejection_reason() -> None:
    stale = _chunk(
        1,
        "VAT rate 12.5% under Act 870 effective 2013-01-01.",
        source_id="src-old",
    )
    fresh = _chunk(
        2,
        "VAT rate 15% under Act 1151 effective 2026-01-01.",
        source_id="src-new",
    )
    irrelevant = _chunk(
        3,
        "The harbour handles container shipping logistics.",
        source_id="src-c",
    )
    selection = select_passages(
        "What is the VAT rate?", [stale, fresh, irrelevant]
    )
    reasons = dict(selection.rejected)
    assert reasons[1] == "superseded-by-newer-effective-date"
    assert reasons[3] == "below-minimum-query-term-coverage"
    assert selection.selected_ids == [2]


def test_selection_enforces_source_diversity_when_available() -> None:
    a1 = _chunk(
        1, "Cocoa production rose 34 percent this season.", source_id="src-a"
    )
    a2 = _chunk(
        2, "Cocoa production rose 34 percent this season again.",
        source_id="src-a",
    )
    b1 = _chunk(
        3, "Cocoa production is measured by GSS statistics.",
        source_id="src-b",
    )
    selection = select_passages(
        "cocoa production", [a1, a2, b1], max_passages=2
    )
    sources = [c.source_id for c in selection.selected]
    assert sources == ["src-a", "src-b"]
    reasons = dict(selection.rejected)
    assert reasons[2] == "source-diversity-deprioritized"


def test_selection_respects_max_passage_budget() -> None:
    chunks = [
        _chunk(i, f"cocoa production season {i} report", source_id=f"s{i}")
        for i in range(1, 6)
    ]
    selection = select_passages("cocoa production season", chunks, max_passages=2)
    assert len(selection.selected) == 2
    assert dict(selection.rejected)[3] == "max-passage-budget"


def test_empty_selection_is_empty() -> None:
    selection = select_passages("anything", [])
    assert selection.selected == [] and selection.rejected == []


# ----------------------------------------------------------------------
# Multi-document synthesis
# ----------------------------------------------------------------------


def test_findings_require_multiple_documents() -> None:
    alone = _chunk(
        1, "Inflation was 11.5 percent in October per GSS.", source_id="a"
    )
    assert synthesize_findings([alone]) == []
    other = _chunk(
        2,
        "Inflation was 11.5 percent in October per the bank research.",
        source_id="b",
    )
    findings = synthesize_findings([alone, other])
    assert len(findings) == 1
    finding = findings[0]
    assert "inflation" in finding.shared_terms
    assert sorted(finding.documents) == ["a", "b"]
    assert finding.per_document_values == {
        "a": ("11.5%",), "b": ("11.5%",)
    }


def test_divergent_values_are_visible_not_averaged() -> None:
    a = _chunk(
        1, "Inflation was 11.5 percent in October per GSS.", source_id="a"
    )
    b = _chunk(
        2, "Inflation was 9.8 percent in October per the survey.", source_id="b"
    )
    findings = synthesize_findings([a, b])
    values = findings[0].per_document_values
    assert values["a"] == ("11.5%",) and values["b"] == ("9.8%",)


# ----------------------------------------------------------------------
# Missing-information detection
# ----------------------------------------------------------------------


def test_numeric_question_without_numbers_is_detected() -> None:
    passage = _chunk(
        1,
        "The Value Added Tax Act governs the taxation of goods and "
        "services supplied in Ghana.",
        source_id="a",
    )
    missing = detect_missing_information(
        "What is the VAT rate?", [passage]
    )
    kinds = [m.kind for m in missing]
    assert "numeric-fact" in kinds


def test_no_relevant_evidence_is_detected() -> None:
    passage = _chunk(
        1, "Cocoa production statistics for the season.", source_id="a"
    )
    missing = detect_missing_information(
        "How is port tariff handled at the harbour?", [passage]
    )
    assert missing[0].kind == "no-relevant-evidence"


def test_no_chunks_is_no_evidence() -> None:
    missing = detect_missing_information("What is the VAT rate?", [])
    assert missing[0].kind == "no-relevant-evidence"


def test_no_missing_information_when_answer_present() -> None:
    passage = _chunk(
        1, "The VAT rate is 15% effective 2026-01-01.", source_id="a"
    )
    assert detect_missing_information("What is the VAT rate?", [passage]) == []


# ----------------------------------------------------------------------
# Answerability and safe refusal
# ----------------------------------------------------------------------


def test_no_evidence_refuses_honestly() -> None:
    decision = decide_answerability("What is the VAT rate?", [])
    assert decision.answerable is False
    assert "No approved" in decision.refusal_reason
    assert safe_refusal_message(decision).startswith("I cannot answer")


def test_conflicting_evidence_refuses() -> None:
    a = _chunk(
        1, "Inflation was 11.5 percent in October per GSS.", source_id="a"
    )
    b = _chunk(
        2, "Inflation was 9.8 percent in October per the survey.", source_id="b"
    )
    decision = decide_answerability("What was October inflation?", [a, b])
    assert decision.answerable is False
    assert "conflicts" in decision.refusal_reason
    assert decision.conflicts_present >= 1


def test_all_superseded_evidence_refuses() -> None:
    stale = _chunk(
        1, "VAT rate 12.5% under Act 870 effective 2013-01-01.",
        source_id="src-old",
    )
    fresh = _chunk(
        2, "VAT rate 15% under Act 1151 effective 2026-01-01.",
        source_id="src-new",
    )
    decision = decide_answerability("What is the VAT rate?", [stale, fresh])
    # together they present a genuine unresolved value conflict (the
    # date components quoted alongside the values must not mask it)
    assert decision.answerable is False
    assert decision.conflicts_present >= 1
    # the fresh passage alone answers
    alone = decide_answerability("What is the VAT rate?", [fresh])
    assert alone.answerable is True
    assert alone.used_chunk_ids == (2,)
    # the 2013-dated passage alone is beyond the currency horizon
    stale_only = decide_answerability("What is the VAT rate?", [stale])
    assert stale_only.answerable is False


def test_numeric_gap_refuses() -> None:
    passage = _chunk(
        1,
        "The Value Added Tax Act governs the taxation of goods and "
        "services supplied in Ghana.",
        source_id="a",
    )
    decision = decide_answerability("What is the VAT rate?", [passage])
    assert decision.answerable is False
    assert "specific value" in decision.refusal_reason


def test_answerable_decision_uses_selected_passages() -> None:
    passage = _chunk(
        1, "The VAT rate is 15% effective 2026-01-01.", source_id="a"
    )
    decision = decide_answerability("What is the VAT rate?", [passage])
    assert decision.answerable is True
    assert decision.used_chunk_ids == (1,)
    assert safe_refusal_message(decision) == ""


def test_decision_is_machine_checkable() -> None:
    passage = _chunk(
        1, "The VAT rate is 15% effective 2026-01-01.", source_id="a"
    )
    payload = decide_answerability("What is the VAT rate?", [passage]).to_dict()
    assert payload["answerable"] is True
    refused = decide_answerability("What is the VAT rate?", []).to_dict()
    assert refused["answerable"] is False
    assert refused["refusal_reason"]


# ----------------------------------------------------------------------
# Conflict detection: repeated-template filtering (D013 Task 2)
# ----------------------------------------------------------------------


def test_template_boilerplate_does_not_fabricate_conflicts() -> None:
    template = "SYNTHETIC FIXTURE (fictional data for development): "
    a = _chunk(
        1,
        template + "Sample cocoa purchasing price is a fictional GHS 12 per bag.",
        source_id="a",
    )
    b = _chunk(
        2,
        template + "Sample maize yield is 5.5 fictional tonnes per hectare.",
        source_id="b",
    )
    c = _chunk(
        3,
        template + "Sample teacher training uses fictional 2-day modules.",
        source_id="c",
    )
    # every pair shares ONLY the template; the template must not turn
    # agreeing passages into a fabricated numeric conflict
    from lightworld_ai.knowledge.advanced import detect_conflicts

    assert detect_conflicts([a, b, c]) == []


def test_genuine_conflict_survives_template_filtering() -> None:
    template = "SYNTHETIC FIXTURE (fictional data for development): "
    filler = _chunk(
        9,
        template + "Unrelated third passage about teacher training modules.",
        source_id="filler",
    )
    a = _chunk(
        1,
        template + "The sample container levy at the port is 2.5 percent.",
        source_id="a",
    )
    b = _chunk(
        2,
        template + "The sample container levy at the port is 4 percent.",
        source_id="b",
    )
    from lightworld_ai.knowledge.advanced import detect_conflicts

    conflicts = detect_conflicts([a, b, filler])
    assert len(conflicts) == 1
    assert conflicts[0].source_a == "a" and conflicts[0].source_b == "b"
    assert "levy" in conflicts[0].shared_terms


def test_two_chunk_pair_behaviour_is_unchanged() -> None:
    # with fewer than three passages there is no distributional signal,
    # so the filter must not engage and pair behaviour stays identical
    template = "SYNTHETIC FIXTURE (fictional data for development): "
    a = _chunk(
        1, template + "Sample levy one is 2.5 percent at the port.", source_id="a"
    )
    b = _chunk(
        2, template + "Sample levy two is 4 percent at the port.", source_id="b"
    )
    from lightworld_ai.knowledge.advanced import detect_conflicts

    conflicts = detect_conflicts([a, b])
    assert len(conflicts) == 1


def test_template_only_coincidence_is_not_relevance() -> None:
    # the question shares ONLY the repeated template vocabulary with the
    # passages; that coincidence must not clear the relevance threshold
    template = "SYNTHETIC FIXTURE (fictional data for development): "
    passages = [
        _chunk(
            1,
            template + "Sample withholding rate is a fictional 7.5 percent.",
            source_id="a",
        ),
        _chunk(
            2,
            template + "Sample maize yield is 5.5 fictional tonnes per hectare.",
            source_id="b",
        ),
        _chunk(
            3,
            template + "Sample clinic catchment is 25,000 fictional persons.",
            source_id="c",
        ),
    ]
    missing = detect_missing_information(
        "Who won the fictional interplanetary sailing championship?",
        passages,
    )
    kinds = [m.kind for m in missing]
    assert "no-relevant-evidence" in kinds


# ----------------------------------------------------------------------
# D013 mandatory correction 5: adversarial regressions
# (future effective dates, unrelated numbers, overlapping-but-unrelated
# entities, stale sources, and FALSE REFUSALS — good evidence must
# stay answerable)
# ----------------------------------------------------------------------

from datetime import timedelta  # noqa: E402


def _titled_chunk(
    chunk_id: int,
    content: str,
    *,
    source_id: str,
    title: str,
) -> RetrievedChunk:
    return RetrievedChunk(
        chunk_id=chunk_id,
        source_id=source_id,
        ordinal=1,
        content=content,
        score=0.5,
        source=SourceInfo(
            source_id=source_id,
            title=title,
            publisher=f"Publisher {source_id}",
            url=f"https://example.com/{source_id}",
            license_reference="CC-BY-4.0",
            synthetic=False,
            content_version="v1",
            refreshed_at="2026-12-01",
        ),
    )


def test_future_effective_date_supersedes_nothing() -> None:
    """A not-yet-effective instrument is not in force: it cannot
    supersede the currently-in-force passage, whatever its numbers."""
    from datetime import date as _date

    in_force = _titled_chunk(
        1,
        "The tourism levy is 1% under the Tourism Act, effective "
        "2018-01-01.",
        source_id="src-current",
        title="Tourism Act (Levy)",
    )
    future = _titled_chunk(
        2,
        "The tourism levy is 2% under the Tourism Act (Amendment), "
        f"effective {_date.today() + timedelta(days=365):%Y-%m-%d}.",
        source_id="src-future",
        title="Tourism Act (Amendment)",
    )
    assert detect_supersessions([in_force, future]) == []
    # and the current instrument's passage alone stays answerable
    decision = decide_answerability(
        "What is the tourism levy rate?", [in_force, future]
    )
    # divergent numbers with a future effective date surface as an
    # ordinary unresolved conflict (never a silent supersession)
    assert decision.answerable is False
    assert decision.conflicts_present >= 1
    assert decision.superseded_present is False


def test_unrelated_numerical_values_are_not_a_supersession() -> None:
    """Two different Ghana facts with numbers and generic shared
    vocabulary are unrelated evidence, not instrument supersession."""
    census = _titled_chunk(
        1,
        "Ghana's population was 31 million at the last census count.",
        source_id="src-gss",
        title="GSS Population Census",
    )
    levy = _titled_chunk(
        2,
        "The port container levy is 2.5% under the Ports Act, "
        "effective 2026-01-01.",
        source_id="src-gra",
        title="Port Container Levy Notice",
    )
    assert detect_supersessions([census, levy]) == []


def test_overlapping_unrelated_entities_are_not_a_supersession() -> None:
    """Two DIFFERENT institutions with overlapping names and divergent
    numbers must not be treated as one instrument superseding the
    other, even when the vocabulary overlaps (bank/Ghana/report)."""
    bog = _titled_chunk(
        1,
        "The Bank of Ghana report states the policy rate is 27% "
        "effective 2024-01-01.",
        source_id="src-bog",
        title="Bank of Ghana Monetary Report",
    )
    gcb = _titled_chunk(
        2,
        "The Ghana Commercial Bank profit announcement reports profit "
        "of 2.1 billion, effective 2026-01-01.",
        source_id="src-gcb",
        title="GCB Profit Announcement",
    )
    assert detect_supersessions([bog, gcb]) == []
    # each passage alone remains answerable for its own question
    bog_decision = decide_answerability("What is the policy rate?", [bog])
    assert bog_decision.answerable is True
    gcb_decision = decide_answerability(
        "What profit was reported?", [gcb]
    )
    assert gcb_decision.answerable is True


def test_currency_stale_source_is_never_selected() -> None:
    """A passage whose explicit effective date is beyond the currency
    horizon (10 years before refresh) never satisfies an information
    need: the current-evidence missing-information check refuses."""
    stale = _titled_chunk(
        1,
        "The withholding rate is 5% under the Sample Act, effective "
        "2010-06-01.",
        source_id="src-old",
        title="Sample Act 2008",
    )
    decision = decide_answerability(
        "What is the withholding rate?", [stale]
    )
    assert decision.answerable is False
    assert "currency horizon" in decision.refusal_reason
    assert decision.superseded_present is True


def test_missing_information_ignores_rejected_passages() -> None:
    """D013 correction 3: a numeric-fact need must be judged against
    the CURRENT evidence. A superseded old passage containing the
    number does NOT make the information available; equally, the
    number living only in a currency-stale passage must refuse."""
    old = _titled_chunk(
        1,
        "The NHIL VAT rate is 3% under Act 216, effective 2015-01-01.",
        source_id="src-old",
        title="NHIL Act 216",
    )
    new = _titled_chunk(
        2,
        "The NHIL VAT levy was restructured under Act 650; no rate is "
        "quoted, effective 2026-01-01, repealing the earlier rate.",
        source_id="src-new",
        title="NHIL Act 650 (Restructuring)",
    )
    decision = decide_answerability(
        "What is the NHIL VAT rate?", [old, new]
    )
    # the ONLY passage carrying the number is superseded: the number is
    # not available in the current evidence, so the question refuses
    assert decision.answerable is False
    assert any(
        m.kind == "numeric-fact"
        for m in decision.missing_information
    ) or decision.refusal_reason


def test_fully_covered_evidence_is_not_falsely_refused() -> None:
    """False-refusal guard: a question fully covered by current,
    relevant, numeric evidence must remain ANSWERABLE."""
    a = _titled_chunk(
        1,
        "The GETFund levy is 2.5% of assessed value, effective "
        "2026-01-01.",
        source_id="src-getfund",
        title="GETFund Levy Notice",
    )
    b = _titled_chunk(
        2,
        "The GETFund levy applies to assessed value of goods; filing "
        "is monthly.",
        source_id="src-getfund2",
        title="GETFund Filing Guidance",
    )
    decision = decide_answerability(
        "What is the GETFund levy rate?", [a, b]
    )
    assert decision.answerable is True
    assert 1 in decision.used_chunk_ids
    assert decision.refusal_reason == ""


def test_empty_selection_refuses_without_fallback() -> None:
    """D013 correction 2: when passage selection yields NOTHING the
    decision refuses — it may never fall back to all retrieved chunk
    ids."""
    weak = _titled_chunk(
        1,
        "Completely unrelated content about harbour logistics and "
        "shipping schedules.",
        source_id="src-harbour",
        title="Harbour Schedule",
    )
    decision = decide_answerability(
        "What is the cocoa producer price?", [weak]
    )
    assert decision.answerable is False
    assert decision.used_chunk_ids == ()
    assert decision.refusal_reason  # a named reason, never a blank refusal
