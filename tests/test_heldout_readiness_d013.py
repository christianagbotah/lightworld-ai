"""DIRECTIVE 013 Task 7: held-out qualification run readiness preflight."""
from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / "scripts" / "heldout_run_readiness.py"

spec = importlib.util.spec_from_file_location("heldout_readiness", SCRIPT)
module = importlib.util.module_from_spec(spec)
sys.modules["heldout_readiness"] = module
spec.loader.exec_module(module)


def test_preflight_contract_is_ready_but_not_runnable_now() -> None:
    """The sealed contract, gate constants and record reconciliation all
    hold; the hosted-compute blocker is honestly recorded as data."""
    captured: dict[str, object] = {}

    original_print = print

    def fake_print(*args: object, **kwargs: object) -> None:
        captured["output"] = str(args[0]) if args else ""

    import builtins

    builtins.print = fake_print  # type: ignore[assignment]
    try:
        code = module.main([])
    finally:
        builtins.print = original_print  # type: ignore[assignment]
    payload = json.loads(str(captured["output"]))
    assert code == 0, "contract readiness failed"
    assert payload["contract_ready"] is True
    assert payload["runnable_now"] is False
    by_check = {c["check"]: c for c in payload["checks"]}
    assert by_check["sealed-suite-contract"]["ok"] is True
    assert by_check["gate-constants"]["ok"] is True
    assert by_check["existing-records-reconcile"]["ok"] is True
    hosted = by_check["hosted-compute-available"]
    assert hosted["ok"] is False
    assert "disabled" in str(hosted["detail"])
    assert "never installed on the shared dev VPS" in str(hosted["detail"])
    assert payload["records_examined"] == [
        "HELDOUT-RUN-001", "HELDOUT-RUN-002"
    ]


def test_blockers_are_named_not_silent() -> None:
    from heldout_readiness import HOSTED_CI_STATUS
    assert "disabled" in HOSTED_CI_STATUS
