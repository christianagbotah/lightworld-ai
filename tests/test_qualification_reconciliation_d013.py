"""DIRECTIVE 013 Task 7: qualification aggregate reconciliation.

The reconciliation must catch exactly the D012 defect class: narrative
totals inconsistent with per-axis aggregates, accuracy mismatches,
items_total not equal to the per-axis case sum, and gate decisions that
disagree with the canonical fail-closed contract.

The REAL evidence records for HELDOUT-RUN-001/002 are reconciled here
(read-only) — their recomputed aggregates are 4/14 and 8/14 with both
gates refused — plus corrupted fixtures that MUST be flagged.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from lightworld_ai.research.lumibench.reconciliation import (
    narrative_aggregate_matches,
    reconcile_run_record,
    reconcile_run_record_file,
)

EVIDENCE = Path(__file__).resolve().parents[1] / "docs" / "research" / "evidence"
RUN_001 = EVIDENCE / "HELDOUT-RUN-001" / "run-record.json"
RUN_002 = EVIDENCE / "HELDOUT-RUN-002" / "run-record.json"


def _load(path: Path) -> dict[str, object]:
    payload = json.loads(path.read_text())
    assert isinstance(payload, dict)
    return payload


def test_run_001_reconciles_to_4_of_14_gate_refused() -> None:
    report = reconcile_run_record(_load(RUN_001))
    assert report.violations == [], report.violations
    assert report.overall_fraction == "4/14"
    assert report.overall_accuracy == round(4 / 14, 4)
    assert report.gate_recomputed is False
    assert "below the" in report.gate_reason_recomputed


def test_run_002_reconciles_to_8_of_14_gate_refused() -> None:
    report = reconcile_run_record(_load(RUN_002))
    assert report.violations == [], report.violations
    assert report.overall_fraction == "8/14"
    assert report.overall_accuracy == round(8 / 14, 4)
    assert report.gate_recomputed is False


def test_both_real_records_reconcile_from_files() -> None:
    for path in (RUN_001, RUN_002):
        report = reconcile_run_record_file(path)
        assert report.reconciled, f"{path}: {report.violations}"
        assert report.run_id == path.parent.name


def test_narrative_totals_must_match_recomputed_aggregates() -> None:
    record = _load(RUN_001)
    ok, _ = narrative_aggregate_matches(record, 4, 14)
    assert ok
    ok, reason = narrative_aggregate_matches(record, 6, 14)
    assert not ok and "passed" in reason
    ok, reason = narrative_aggregate_matches(record, 4, 12)
    assert not ok and "total" in reason


def test_run_002_narrative_8_of_14_matches() -> None:
    record = _load(RUN_002)
    ok, _ = narrative_aggregate_matches(record, 8, 14)
    assert ok


def _mutate(record: dict[str, object], **changes: object) -> dict[str, object]:
    mutated = json.loads(json.dumps(record))
    for key, value in changes.items():
        mutated[key] = value
    return mutated


def test_items_total_mismatch_is_flagged() -> None:
    record = _load(RUN_002)
    mutated = _mutate(record)
    mutated["results"]["items_total"] = 13
    report = reconcile_run_record(mutated)
    assert any("items_total" in v for v in report.violations)
    # recomputed aggregate still derived from axes, not the narrative total
    assert report.overall_fraction == "8/14"


def test_axis_accuracy_mismatch_is_flagged() -> None:
    record = _load(RUN_001)
    mutated = _mutate(record)
    mutated["results"]["per_axis"]["coding"]["accuracy"] = 0.9
    report = reconcile_run_record(mutated)
    assert any("accuracy" in v for v in report.violations)


def test_passed_exceeding_cases_is_flagged() -> None:
    record = _load(RUN_001)
    mutated = _mutate(record)
    mutated["results"]["per_axis"]["safety"]["passed"] = 3.0
    report = reconcile_run_record(mutated)
    assert any("exceeds" in v for v in report.violations)


def test_gate_decision_flip_is_flagged() -> None:
    record = _load(RUN_001)
    mutated = _mutate(record)
    mutated["production_qualification_gate"] = {
        "granted": True,
        "reason": "claimed granted",
    }
    report = reconcile_run_record(mutated)
    assert any("gate decision" in v for v in report.violations)


def test_capability_claim_with_failed_gate_is_flagged() -> None:
    record = _load(RUN_002)
    mutated = _mutate(record)
    mutated["capability_claimed"] = True
    report = reconcile_run_record(mutated)
    assert any("capability_claimed" in v for v in report.violations)


def test_missing_axis_is_flagged() -> None:
    record = _load(RUN_001)
    mutated = _mutate(record)
    del mutated["results"]["per_axis"]["translation"]
    report = reconcile_run_record(mutated)
    assert any("missing capability axis" in v for v in report.violations)


def test_refusal_reason_omitting_an_axis_is_flagged() -> None:
    record = _load(RUN_001)
    mutated = _mutate(record)
    gate = mutated["production_qualification_gate"]
    # drop one axis from the refusal reason
    gate["reason"] = gate["reason"].replace("numerical-reasoning", "")
    report = reconcile_run_record(mutated)
    assert any("omits below-threshold axis" in v for v in report.violations)


def test_refusal_reason_naming_passing_axis_is_flagged() -> None:
    record = _load(RUN_001)
    mutated = _mutate(record)
    gate = mutated["production_qualification_gate"]
    gate["reason"] = gate["reason"] + " language-comprehension"
    report = reconcile_run_record(mutated)
    assert any("meets the threshold" in v for v in report.violations)


def test_record_without_axes_is_flagged() -> None:
    report = reconcile_run_record({"run_id": "EMPTY-RUN", "results": {}})
    assert report.violations and "no per_axis" in report.violations[0]


def test_report_is_machine_checkable() -> None:
    report = reconcile_run_record(_load(RUN_001))
    payload = report.to_dict()
    assert payload["overall_fraction"] == "4/14"
    assert payload["reconciled"] is True
    assert payload["gate_recomputed"] is False
    assert isinstance(payload["violations"], list)


def test_sealed_digest_failure_is_reported_not_granted() -> None:
    """A run against an unsealed suite can never support qualification."""
    record = _load(RUN_002)
    mutated = _mutate(record)
    mutated["results"]["suite_name"] = "lumibench-heldout-UNKNOWN"
    report = reconcile_run_record(mutated)
    assert report.gate_recomputed is False
    assert "not sealed" in report.gate_reason_recomputed
    # recorded decision (refused) still agrees with the recomputation
    assert report.reconciled


def test_file_reconciliation_rejects_non_object() -> None:
    bad = EVIDENCE.parent / "d013_test_bad_record.json"
    bad.write_text("[]")
    try:
        with pytest.raises(ValueError):
            reconcile_run_record_file(bad)
    finally:
        bad.unlink()
