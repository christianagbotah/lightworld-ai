"""Reconcile qualification run records (DIRECTIVE 013 Task 7).

Read-only reconciliation of aggregate integrity for every held-out run
record under docs/research/evidence/: recomputes per-axis accuracy,
overall aggregate, the fail-closed production-qualification gate, and
flags any narrative-total or decision inconsistency (the D012 defect
class). Nothing is modified; no confidential item content is read
(run records carry aggregates only).

Usage:

    python scripts/reconcile_qualification.py            # all records
    python scripts/reconcile_qualification.py \
        --record docs/research/evidence/HELDOUT-RUN-001/run-record.json
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "src"))

from lightworld_ai.research.lumibench.reconciliation import (  # noqa: E402
    ReconciliationReport,
    reconcile_run_record,
)

EVIDENCE_DIR = REPO_ROOT / "docs" / "research" / "evidence"


def _iter_run_records(explicit: list[Path] | None) -> list[Path]:
    if explicit:
        return [Path(p) for p in explicit]
    records: list[Path] = []
    if EVIDENCE_DIR.is_dir():
        for run_dir in sorted(EVIDENCE_DIR.iterdir()):
            candidate = run_dir / "run-record.json"
            if run_dir.is_dir() and candidate.is_file():
                records.append(candidate)
    return records


def _print_report(report: ReconciliationReport) -> None:
    print(f"[{report.run_id}]")
    print(f"  overall recomputed : {report.overall_fraction} "
          f"(accuracy {report.overall_accuracy})")
    print(f"  gate recomputed    : "
          f"{'GRANTED' if report.gate_recomputed else 'REFUSED'} — "
          f"{report.gate_reason_recomputed}")
    if report.below_threshold_axes:
        print(f"  below threshold    : {', '.join(report.below_threshold_axes)}")
    if report.violations:
        print("  VIOLATIONS:")
        for violation in report.violations:
            print(f"    - {violation}")
    else:
        print("  reconciled         : no violations")
    print()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--record",
        action="append",
        dest="records",
        help="specific run-record.json path(s); default: all evidence records",
    )
    args = parser.parse_args(argv)

    paths = _iter_run_records(args.records)
    if not paths:
        print("no run records found", file=sys.stderr)
        return 2

    reports: list[ReconciliationReport] = []
    for path in paths:
        payload = json.loads(path.read_text())
        if not isinstance(payload, dict):
            print(f"{path}: not a run record object; skipped", file=sys.stderr)
            continue
        report = reconcile_run_record(payload)
        reports.append(report)
        _print_report(report)

    failed = [r for r in reports if not r.reconciled]
    print(f"reconciled {len(reports)} run record(s); "
          f"{len(failed)} with violations")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
