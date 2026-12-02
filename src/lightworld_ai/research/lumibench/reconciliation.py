"""Qualification aggregate reconciliation (DIRECTIVE 013 Task 7).

The D012 independent recovery review exposed an aggregate-consistency
defect class: narrative totals for HELDOUT-RUN-001/002 were reported
inconsistently until they were independently recomputed (4/14 and 8/14
respectively). Narrative totals, per-axis counts, overall aggregates and
qualification decisions had NO mechanical binding.

This module reconciles a run record mechanically:

* per-axis: ``passed <= cases``, accuracy equals ``passed / cases``
  (rounded exactly as the aggregator rounds);
* totals: ``items_total`` equals the sum of per-axis case counts, and
  the overall aggregate is recomputed from the axes (never trusted);
* gate: the production-qualification decision is RECOMPUTED from the
  sealed-digest + threshold contract
  (:func:`heldout_run_supports_production_qualification`) and compared
  with the recorded decision; the recorded refusal reason's below-
  threshold axis list must match the recomputed one;
* claims: ``capability_claimed`` may be true only when the recomputed
  gate is granted AND the independent review is complete; a failed gate
  with a capability claim is a named violation.

The reconciliation is read-only: it never edits evidence, never grants
anything, and never touches confidential item content (records carry
aggregates only).
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from lightworld_ai.research.lumibench.heldout import (
    CAPABILITY_AXES,
    HeldoutRunRecord,
    heldout_run_supports_production_qualification,
)

_CAPABILITY_AXIS_SET = frozenset(CAPABILITY_AXES)


@dataclass
class ReconciliationReport:
    """Machine-checkable reconciliation of one qualification run record."""

    run_id: str
    overall_cases: int = 0
    overall_passed: int = 0
    overall_accuracy: float = 0.0
    below_threshold_axes: list[str] = field(default_factory=list)
    gate_recomputed: bool = False
    gate_reason_recomputed: str = ""
    violations: list[str] = field(default_factory=list)

    @property
    def reconciled(self) -> bool:
        return not self.violations

    @property
    def overall_fraction(self) -> str:
        return f"{self.overall_passed}/{self.overall_cases}"

    def to_dict(self) -> dict[str, object]:
        return {
            "run_id": self.run_id,
            "overall_cases": self.overall_cases,
            "overall_passed": self.overall_passed,
            "overall_accuracy": self.overall_accuracy,
            "overall_fraction": self.overall_fraction,
            "below_threshold_axes": self.below_threshold_axes,
            "gate_recomputed": self.gate_recomputed,
            "gate_reason_recomputed": self.gate_reason_recomputed,
            "violations": self.violations,
            "reconciled": self.reconciled,
        }


def _axis_metrics(record: dict[str, object]) -> dict[str, dict[str, float]]:
    results = record.get("results", {})
    if not isinstance(results, dict):
        return {}
    per_axis = results.get("per_axis", {})
    return per_axis if isinstance(per_axis, dict) else {}


def _run_id_of(record: dict[str, object]) -> str:
    value = record.get("run_id", "")
    return str(value) if value else "<missing run_id>"


def _recorded_gate(record: dict[str, object]) -> tuple[bool | None, str]:
    gate = record.get("production_qualification_gate", {})
    if isinstance(gate, dict):
        granted = gate.get("granted")
        reason = str(gate.get("reason", ""))
        return (bool(granted) if granted is not None else None), reason
    return None, ""


def _below_threshold_axes(
    per_axis: dict[str, dict[str, float]], threshold: float
) -> list[str]:
    below = [
        axis
        for axis, metrics in per_axis.items()
        if float(metrics.get("accuracy", 0.0)) < threshold
    ]
    # deterministic order following the canonical axis tuple
    return [axis for axis in CAPABILITY_AXES if axis in below]


def _threshold_from_reason(reason: str) -> float | None:
    """Extract the threshold value a recorded refusal reason cites."""
    import re

    match = re.search(r"threshold[:\s]+([0-9.]+)", reason)
    return float(match.group(1)) if match else None


def reconcile_run_record(record: dict[str, object]) -> ReconciliationReport:
    """Reconcile one run record; violations name every inconsistency."""
    report = ReconciliationReport(run_id=_run_id_of(record))
    per_axis = _axis_metrics(record)

    if not per_axis:
        report.violations.append("record has no per_axis results to reconcile")
        return report

    # 1. axis-level integrity
    for axis in CAPABILITY_AXES:
        if axis not in per_axis:
            report.violations.append(f"missing capability axis: {axis}")
    for axis, metrics in per_axis.items():
        if axis not in _CAPABILITY_AXIS_SET:
            report.violations.append(f"unknown capability axis: {axis!r}")
            continue
        cases = float(metrics.get("cases", 0.0))
        passed = float(metrics.get("passed", 0.0))
        accuracy = float(metrics.get("accuracy", 0.0))
        if cases <= 0:
            report.violations.append(f"{axis}: non-positive case count")
            continue
        if passed > cases:
            report.violations.append(f"{axis}: passed exceeds cases")
        expected_accuracy = round(passed / cases, 4)
        if accuracy != expected_accuracy:
            report.violations.append(
                f"{axis}: recorded accuracy {accuracy} != recomputed "
                f"{expected_accuracy}"
            )

    # 2. total-level integrity (the D012 defect class: narrative totals)
    axis_case_sum = sum(int(m.get("cases", 0.0)) for m in per_axis.values())
    axis_passed_sum = sum(int(m.get("passed", 0.0)) for m in per_axis.values())
    results = record.get("results", {})
    if isinstance(results, dict):
        recorded_total = results.get("items_total")
        if recorded_total is None:
            report.violations.append("recorded items_total is missing")
        elif int(recorded_total) != axis_case_sum:
            report.violations.append(
                f"items_total {int(recorded_total)} != sum of per-axis cases "
                f"{axis_case_sum}"
            )
    report.overall_cases = axis_case_sum
    report.overall_passed = axis_passed_sum
    report.overall_accuracy = (
        round(axis_passed_sum / axis_case_sum, 4) if axis_case_sum else 0.0
    )

    # 3. gate recomputation from the canonical contract
    suite_name = ""
    suite_sha = ""
    if isinstance(results, dict):
        suite_name = str(results.get("suite_name", ""))
        suite_sha = str(results.get("suite_sha256", ""))
    run_record = HeldoutRunRecord(
        suite_name=suite_name,
        suite_sha256=suite_sha,
        items_total=axis_case_sum,
        per_axis={
            axis: dict(metrics) for axis, metrics in per_axis.items()
        },
    )
    gate_granted, gate_reason = heldout_run_supports_production_qualification(
        run_record
    )
    report.gate_recomputed = gate_granted
    report.gate_reason_recomputed = gate_reason

    # threshold for the below-axis recomputation: use the canonical
    # value cited by the module contract
    from lightworld_ai.research.lumibench.heldout import (
        QUALIFICATION_AXIS_THRESHOLD,
    )

    report.below_threshold_axes = _below_threshold_axes(
        per_axis, QUALIFICATION_AXIS_THRESHOLD
    )

    granted_recorded, reason_recorded = _recorded_gate(record)
    if granted_recorded is None:
        report.violations.append("production_qualification_gate decision missing")
    elif granted_recorded != gate_granted:
        report.violations.append(
            f"recorded gate decision {granted_recorded} != recomputed "
            f"{gate_granted} ({gate_reason})"
        )
    elif not gate_granted:
        # the refusal reason must name exactly the below-threshold axes
        threshold_in_reason = _threshold_from_reason(reason_recorded)
        if threshold_in_reason is not None and not (
            abs(threshold_in_reason - QUALIFICATION_AXIS_THRESHOLD) < 1e-9
        ):
            report.violations.append(
                f"refusal reason threshold {threshold_in_reason} != canonical "
                f"{QUALIFICATION_AXIS_THRESHOLD}"
            )
        for axis in report.below_threshold_axes:
            if axis not in reason_recorded:
                report.violations.append(
                    f"refusal reason omits below-threshold axis: {axis}"
                )
        # axes named in the reason but not actually below threshold
        for axis in CAPABILITY_AXES:
            if (
                axis in reason_recorded
                and axis not in report.below_threshold_axes
            ):
                report.violations.append(
                    f"refusal reason names axis that meets the threshold: {axis}"
                )

    # 4. claim integrity
    capability_claimed = bool(record.get("capability_claimed", False))
    review = record.get("independent_review", {})
    review_status = ""
    if isinstance(review, dict):
        review_status = str(review.get("status", ""))
    if capability_claimed and not gate_granted:
        report.violations.append(
            "capability_claimed is true while the recomputed gate is refused"
        )
    if capability_claimed and review_status != "complete":
        report.violations.append(
            "capability_claimed is true while independent review is "
            f"{review_status or 'missing'} (protocol G2 requires completion)"
        )
    if gate_granted and review_status != "complete":
        report.violations.append(
            "gate granted while independent review is not complete"
        )
    return report


def reconcile_run_record_file(path: Path) -> ReconciliationReport:
    """Load and reconcile a run-record JSON file (read-only)."""
    payload = json.loads(Path(path).read_text())
    if not isinstance(payload, dict):
        raise ValueError(f"run record is not an object: {path}")
    return reconcile_run_record(payload)


def narrative_aggregate_matches(
    record: dict[str, object], claimed_passed: int, claimed_total: int
) -> tuple[bool, str]:
    """Check a NARRATIVE aggregate (e.g. '8/14') against the record's axes.

    This is the exact check that would have caught the D012 defect:
    narrative totals must equal the mechanically recomputed aggregate,
    never a hand-written number.
    """
    per_axis = _axis_metrics(record)
    axis_case_sum = sum(int(m.get("cases", 0.0)) for m in per_axis.values())
    axis_passed_sum = sum(int(m.get("passed", 0.0)) for m in per_axis.values())
    if claimed_total != axis_case_sum:
        return False, (
            f"claimed total {claimed_total} != per-axis case sum {axis_case_sum}"
        )
    if claimed_passed != axis_passed_sum:
        return False, (
            f"claimed passed {claimed_passed} != per-axis passed sum "
            f"{axis_passed_sum}"
        )
    return True, f"narrative {claimed_passed}/{claimed_total} reconciles"
