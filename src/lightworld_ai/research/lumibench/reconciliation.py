"""Qualification aggregate reconciliation (DIRECTIVE 013 Task 7).

The D012 independent recovery review exposed an aggregate-consistency
defect class: narrative totals for HELDOUT-RUN-001/002 were reported
inconsistently until they were independently recomputed (4/14 and 8/14
respectively). Narrative totals, per-axis counts, overall aggregates and
qualification decisions had NO mechanical binding.

This module reconciles a run record mechanically:

* per-axis: ``passed <= cases``, accuracy equals ``passed / cases``
  (rounded exactly as the aggregator rounds);
* counts are STRICTLY validated before any arithmetic (D013 correction
  6): a count that is fractional, negative, non-finite (NaN/Infinity),
  missing, boolean or otherwise wrongly typed is a NAMED violation and
  never silently truncated/ coerced/ crashed on;
* totals: ``items_total`` equals the sum of per-axis case counts (the
  total itself strictly validated), and the overall aggregate is
  recomputed from the axes (never trusted);
* gate: the production-qualification decision is RECOMPUTED from the
  sealed-digest + threshold contract
  (:func:`heldout_run_supports_production_qualification`) and compared
  with the recorded decision — a MALFORMED gate decision (granted not
  a boolean, reason not a string, gate not an object) is a named
  violation, never coerced (``bool("yes")`` never becomes True);
  when per-axis data is malformed the gate cannot be recomputed and
  the record fails closed — it can never support qualification;
* claims: ``capability_claimed`` may be true only when the recomputed
  gate is granted AND the independent review is complete; a failed gate
  with a capability claim is a named violation.

The reconciliation is read-only: it never edits evidence, never grants
anything, and never touches confidential item content (records carry
aggregates only).
"""
from __future__ import annotations

import json
import math
from collections.abc import Mapping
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


def _axis_metrics(
    record: dict[str, object],
) -> dict[str, dict[str, object]]:
    results = record.get("results", {})
    if not isinstance(results, dict):
        return {}
    per_axis = results.get("per_axis", {})
    return per_axis if isinstance(per_axis, dict) else {}


def _run_id_of(record: dict[str, object]) -> str:
    value = record.get("run_id", "")
    return str(value) if value else "<missing run_id>"


def _validated_count(
    metrics: Mapping[str, object], key: str, axis: str, violations: list[str]
) -> float | None:
    """Extract a count that is a real, finite, non-negative, INTEGRAL
    number. Anything else (fractional, negative, NaN/Infinity, missing,
    boolean, string, arbitrary object) is a NAMED violation — never a
    silent truncation, never a crash (D013 correction 6)."""
    if key not in metrics:
        violations.append(f"{axis}: {key} count is missing")
        return None
    value = metrics.get(key)
    if isinstance(value, bool):
        violations.append(
            f"{axis}: {key} count is a boolean ({value}), not a number"
        )
        return None
    if not isinstance(value, (int, float)):
        violations.append(
            f"{axis}: {key} count has invalid type "
            f"{type(value).__name__!r}, not a number"
        )
        return None
    if isinstance(value, float):
        if math.isnan(value) or math.isinf(value):
            violations.append(
                f"{axis}: {key} count is non-finite ({value})"
            )
            return None
        if not value.is_integer():
            violations.append(
                f"{axis}: {key} count is fractional ({value})"
            )
            return None
    if value < 0:
        violations.append(f"{axis}: {key} count is negative ({value})")
        return None
    return float(value)


def _validated_accuracy(
    metrics: Mapping[str, object], axis: str, violations: list[str]
) -> float | None:
    """Extract accuracy that is a real, finite number; any other type
    is a named violation (never coerced from strings, never NaN)."""
    if "accuracy" not in metrics:
        violations.append(f"{axis}: accuracy is missing")
        return None
    value = metrics.get("accuracy")
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        violations.append(
            f"{axis}: accuracy has invalid type "
            f"{type(value).__name__!r}, not a number"
        )
        return None
    if not math.isfinite(float(value)):
        violations.append(f"{axis}: accuracy is non-finite ({value})")
        return None
    return float(value)


def _recorded_gate(
    record: dict[str, object], violations: list[str]
) -> tuple[bool | None, str]:
    """The recorded gate decision, STRICTLY typed: granted must be a
    genuine boolean and reason a string. Malformed decisions are named
    violations, never coerced (``bool('yes')`` must not become True)."""
    gate = record.get("production_qualification_gate")
    if gate is None:
        violations.append("production_qualification_gate decision is missing")
        return None, ""
    if not isinstance(gate, dict):
        violations.append(
            "production_qualification_gate is not an object "
            f"(got {type(gate).__name__!r})"
        )
        return None, ""
    granted = gate.get("granted")
    if not isinstance(granted, bool):
        violations.append(
            "gate decision 'granted' is not a boolean "
            f"(got {type(granted).__name__!r}: {granted!r})"
        )
        return None, ""
    reason = gate.get("reason", "")
    if not isinstance(reason, str):
        violations.append(
            "gate decision 'reason' is not a string "
            f"(got {type(reason).__name__!r})"
        )
        return None, ""
    return granted, reason


def _below_threshold_axes(
    per_axis: dict[str, dict[str, object]], threshold: float
) -> list[str]:
    below: list[str] = []
    for axis, metrics in per_axis.items():
        if not isinstance(metrics, dict):
            continue  # malformed axis: named as a violation elsewhere
        accuracy = metrics.get("accuracy")
        if (
            isinstance(accuracy, (int, float))
            and not isinstance(accuracy, bool)
            and math.isfinite(float(accuracy))
            and float(accuracy) < threshold
        ):
            below.append(axis)
    # deterministic order following the canonical axis tuple
    return [axis for axis in CAPABILITY_AXES if axis in below]


def _threshold_from_reason(reason: str) -> float | None:
    """Extract the threshold value a recorded refusal reason cites."""
    import re

    match = re.search(r"threshold[:\s]+([0-9.]+)", reason)
    return float(match.group(1)) if match else None


def reconcile_run_record(record: dict[str, object]) -> ReconciliationReport:
    """Reconcile one run record; violations name every inconsistency.

    Malformed numeric data is NEVER truncated, coerced or crashed on
    (D013 correction 6): every malformed count/accuracy/gate decision
    is a named violation, and a record with malformed per-axis data
    FAILS CLOSED - the gate cannot be recomputed and the record can
    never support qualification.
    """
    report = ReconciliationReport(run_id=_run_id_of(record))
    per_axis = _axis_metrics(record)

    if not per_axis:
        report.violations.append("record has no per_axis results to reconcile")
        return report

    # 1. axis-level integrity (strictly validated counts)
    for axis in CAPABILITY_AXES:
        if axis not in per_axis:
            report.violations.append(f"missing capability axis: {axis}")
    axis_counts: dict[str, tuple[float, float]] = {}
    malformed_axes = False
    for axis, metrics in per_axis.items():
        if not isinstance(metrics, dict):
            report.violations.append(
                f"{axis}: per-axis metrics is not an object "
                f"(got {type(metrics).__name__!r})"
            )
            malformed_axes = True
            continue
        if axis not in _CAPABILITY_AXIS_SET:
            report.violations.append(f"unknown capability axis: {axis!r}")
            continue
        cases = _validated_count(metrics, "cases", axis, report.violations)
        passed = _validated_count(metrics, "passed", axis, report.violations)
        accuracy = _validated_accuracy(metrics, axis, report.violations)
        if cases is None or passed is None or accuracy is None:
            malformed_axes = True
            continue
        if cases <= 0:
            report.violations.append(
                f"{axis}: non-positive case count ({int(cases)})"
            )
            malformed_axes = True
            continue
        if passed > cases:
            report.violations.append(f"{axis}: passed exceeds cases")
        expected_accuracy = round(passed / cases, 4)
        if accuracy != expected_accuracy:
            report.violations.append(
                f"{axis}: recorded accuracy {accuracy} != recomputed "
                f"{expected_accuracy}"
            )
        axis_counts[axis] = (cases, passed)

    # 2. total-level integrity (the D012 defect class: narrative totals).
    # Totals are computed ONLY from validated counts; a malformed axis
    # makes the full totals not computable (named violation, fail-closed).
    results = record.get("results", {})
    axis_case_sum = sum(cases for cases, _ in axis_counts.values())
    axis_passed_sum = sum(passed for _, passed in axis_counts.values())
    if malformed_axes:
        report.violations.append(
            "per-axis counts are malformed: overall totals and the gate "
            "cannot be reconciled (fail-closed)"
        )
    if isinstance(results, dict):
        total_violations: list[str] = []
        recorded_total = _validated_count(
            {"items_total": results.get("items_total")},
            "items_total",
            "record",
            total_violations,
        )
        if total_violations:
            report.violations.extend(total_violations)
        elif recorded_total is not None and recorded_total != axis_case_sum:
            report.violations.append(
                f"items_total {int(recorded_total)} != sum of per-axis cases "
                f"{int(axis_case_sum)}"
            )
    report.overall_cases = int(axis_case_sum)
    report.overall_passed = int(axis_passed_sum)
    report.overall_accuracy = (
        round(axis_passed_sum / axis_case_sum, 4) if axis_case_sum else 0.0
    )

    # 3. gate recomputation from the canonical contract - only from
    # fully validated per-axis data; malformed data fails closed.
    suite_name = ""
    suite_sha = ""
    if isinstance(results, dict):
        suite_name_value = results.get("suite_name", "")
        suite_sha_value = results.get("suite_sha256", "")
        suite_name = suite_name_value if isinstance(suite_name_value, str) else ""
        suite_sha = suite_sha_value if isinstance(suite_sha_value, str) else ""
    if malformed_axes:
        report.violations.append(
            "gate recomputation refused: per-axis data is malformed "
            "(the record can never support qualification)"
        )
        gate_granted, gate_reason = False, (
            "reconciliation refused: malformed per-axis data"
        )
    else:
        validated_payload = {
            axis: {
                str(key): value
                for key, value in metrics.items()
                if isinstance(value, (int, float))
                and not isinstance(value, bool)
            }
            for axis, metrics in per_axis.items()
        }
        run_record = HeldoutRunRecord(
            suite_name=suite_name,
            suite_sha256=suite_sha,
            items_total=int(axis_case_sum),
            per_axis=validated_payload,  # type: ignore[arg-type]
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
    granted_recorded, reason_recorded = _recorded_gate(record, report.violations)
    if granted_recorded is not None:
        if granted_recorded != gate_granted:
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
    never a hand-written number. Malformed per-axis counts (fractional,
    negative, non-finite, missing, wrongly typed) make the aggregate
    NOT reconcilable — the check fails closed instead of truncating.
    """
    per_axis = _axis_metrics(record)
    violations: list[str] = []
    axis_case_sum = 0.0
    axis_passed_sum = 0.0
    complete = True
    for axis, metrics in per_axis.items():
        if not isinstance(metrics, dict):
            violations.append(f"{axis}: per-axis metrics is not an object")
            complete = False
            continue
        cases = _validated_count(metrics, "cases", axis, violations)
        passed = _validated_count(metrics, "passed", axis, violations)
        if cases is None or passed is None:
            complete = False
            continue
        axis_case_sum += cases
        axis_passed_sum += passed
    if not complete:
        return False, "; ".join(violations)
    if claimed_total != axis_case_sum:
        return False, (
            f"claimed total {claimed_total} != per-axis case sum "
            f"{int(axis_case_sum)}"
        )
    if claimed_passed != axis_passed_sum:
        return False, (
            f"claimed passed {claimed_passed} != per-axis passed sum "
            f"{int(axis_passed_sum)}"
        )
    return True, f"narrative {claimed_passed}/{claimed_total} reconciles"
