"""Held-out qualification run readiness preflight (DIRECTIVE 013 Task 7).

Fail-closed preflight that answers ONE question mechanically: can a new
confidential HELDOUT qualification run be executed RIGHT NOW? It checks
everything that must hold before the confidential runner is invoked and
reports every blocker by name. It grants nothing, reads no item content
and touches no confidential data.

Checks:

1. SEALED SUITE CONTRACT — every sealed suite digest in the repository
   contract is present and structurally valid (name/sha256 pairs).
2. CANONICAL GATE CONSTANTS — the axis threshold and required axes are
   exactly the contract values (threshold integrity guard).
3. RECONCILIATION TOOLING — the hardened reconciliation passes with
   zero violations on every existing run record under evidence/.
4. EXISTING RECORDS — the recorded aggregates of each run reconcile
   (this is the same read-only check the reviewer runs).
5. RUNTIME BLOCKERS — the honest environment facts that currently
   block a new hosted run (GitHub Actions disabled on the repository
   account, 2026-12-02) are recorded as data, with the standing rule
   that model weights are never installed on the shared dev VPS.

Usage:

    python scripts/heldout_run_readiness.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "src"))

from lightworld_ai.research.lumibench.heldout import (  # noqa: E402
    CAPABILITY_AXES,
    QUALIFICATION_AXIS_THRESHOLD,
    QUALIFICATION_REQUIRED_AXES,
    SEALED_HELDOUT_DIGESTS,
)
from lightworld_ai.research.lumibench.reconciliation import (  # noqa: E402
    reconcile_run_record,
)

EVIDENCE_DIR = REPO_ROOT / "docs" / "research" / "evidence"

# Environment facts recorded at implementation time (D013): GitHub
# Actions is DISABLED on the repository account. Recorded as data; not
# bypassed, not worked around.
HOSTED_CI_STATUS = "disabled (recorded 2026-12-02)"
MODEL_WEIGHTS_ON_DEV_VPS = False  # standing rule, never installed


def main(argv: list[str] | None = None) -> int:
    checks: list[dict[str, object]] = []

    # 1. sealed suite contract
    sealed_ok = bool(SEALED_HELDOUT_DIGESTS)
    sealed_well_formed = all(
        isinstance(name, str)
        and isinstance(digest, str)
        and len(digest) == 64
        and all(c in "0123456789abcdef" for c in digest)
        for name, digest in SEALED_HELDOUT_DIGESTS.items()
    )
    checks.append(
        {
            "check": "sealed-suite-contract",
            "ok": sealed_ok and sealed_well_formed,
            "detail": (
                f"{len(SEALED_HELDOUT_DIGESTS)} sealed suite(s); "
                "digests are 64-hex and structurally valid"
                if sealed_well_formed
                else "sealed digest contract is malformed"
            ),
        }
    )

    # 2. canonical gate constants (threshold integrity guard)
    checks.append(
        {
            "check": "gate-constants",
            "ok": (
                QUALIFICATION_AXIS_THRESHOLD == 0.70
                and tuple(QUALIFICATION_REQUIRED_AXES) == CAPABILITY_AXES
            ),
            "detail": (
                f"threshold={QUALIFICATION_AXIS_THRESHOLD}; required axes "
                f"= all {len(CAPABILITY_AXES)} canonical axes"
            ),
        }
    )

    # 3+4. reconciliation over every existing run record
    records = sorted(EVIDENCE_DIR.glob("HELDOUT-RUN-*/run-record.json"))
    reconciled = 0
    failures: list[str] = []
    for path in records:
        payload = json.loads(path.read_text())
        if not isinstance(payload, dict):
            failures.append(f"{path.parent.name}: run record is not an object")
            continue
        report = reconcile_run_record(payload)
        if report.reconciled:
            reconciled += 1
        else:
            failures.extend(
                f"{report.run_id}: {v}" for v in report.violations[:3]
            )
    checks.append(
        {
            "check": "existing-records-reconcile",
            "ok": not failures and bool(records),
            "detail": (
                f"{reconciled}/{len(records)} run record(s) reconcile "
                "with zero violations"
                if not failures
                else "; ".join(failures[:5])
            ),
        }
    )

    # 5. runtime blockers (honest environment facts)
    hosted_available = HOSTED_CI_STATUS == "available"
    checks.append(
        {
            "check": "hosted-compute-available",
            "ok": hosted_available,
            "detail": (
                f"GitHub Actions status: {HOSTED_CI_STATUS}; model weights "
                "are never installed on the shared dev VPS "
                f"(weights-on-dev-vps={MODEL_WEIGHTS_ON_DEV_VPS}); a new "
                "hosted qualification run cannot execute until hosted "
                "compute is restored by the repository owner"
            ),
        }
    )

    # contract checks are the first three; hosted availability is
    # reported separately as runnable_now
    ready = all(bool(c["ok"]) for c in checks[:3])
    runnable_now = ready and hosted_available
    payload = {
        "preflight": "heldout-run-readiness",
        "directive": "DIRECTIVE 013 Task 7",
        "checks": checks,
        "records_examined": [p.parent.name for p in records],
        "contract_ready": ready,
        "runnable_now": runnable_now,
        "blockers": [
            str(c["detail"]) for c in checks if not c["ok"]
        ],
    }
    print(json.dumps(payload, indent=2))
    # Exit 0 means the CONTRACT is ready (checks 1-4); runnable_now
    # carries the hosted-compute honesty separately.
    return 0 if ready else 1


if __name__ == "__main__":
    raise SystemExit(main())
