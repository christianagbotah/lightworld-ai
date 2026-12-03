"""DIRECTIVE 014 P0-1: LUMI-MATH-003 frozen suite regressions.

Offline, deterministic checks of the preregistered successor suite
(research/lumi_math/v3): the case set is intact and original, every
answerable canonical plan executes to its frozen expectation and binds
correctly, the reviewer's counterexample is caught by the corrected
bridge, and the reused semantic-closure audit agrees with the corrected
counting. No model inference is executed here.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
if str(REPO / "src") not in sys.path:
    sys.path.insert(0, str(REPO / "src"))

# The v3 bridge is loaded under a UNIQUE module name (importlib): several
# suites ship a ``bridge.py`` and plain imports collide in ``sys.modules``
# across test files; the bridge's own header inserts the src and
# lumi_lab/v1 paths it needs for lightworld_ai and the reused
# semantic-closure verifier.
import importlib.util  # noqa: E402

_spec = importlib.util.spec_from_file_location(
    "lumi_math_v3_bridge", REPO / "research" / "lumi_math" / "v3" / "bridge.py"
)
_v3 = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_v3)
bridge_execute = _v3.execute
closure_recount = _v3.closure_recount

CASES = json.loads((REPO / "research/lumi_math/v3/cases.json").read_text())

CANONICAL_PLANS = {
    "RB-DISC-01": "1: percent_decrease(240, 15)\nANSWER @1",
    "RB-DISC-02": "1: percent_decrease(800, 12.5)\nANSWER @1",
    "RB-DISC-03": "1: percent_decrease(1200, 20)\nANSWER @1",
    "RB-DISC-04": "1: percent_decrease(90, 10)\nANSWER @1",
    "RB-SUR-01": "1: percent_increase(200, 5)\nANSWER @1",
    "RB-SUR-02": "1: percent_increase(45, 8)\nANSWER @1",
    "RB-SUR-03": "1: percent_increase(300, 6.5)\nANSWER @1",
    "RB-SUR-04": "1: percent_increase(150, 4)\nANSWER @1",
    "PS-01": "1: percent_decrease(500, 10)\n2: percent_decrease(@1, 5)\nANSWER @2",
    "PS-02": "1: percent_increase(400, 15)\n2: percent_increase(@1, 2)\nANSWER @2",
    "PS-03": "1: percent_decrease(640, 12.5)\n2: percent_increase(@1, 10)\nANSWER @2",
    "PS-04": "1: percent_decrease(900, 20)\n2: percent_increase(@1, 3)\nANSWER @2",
    "UC-01": "1: percent_decrease(240, 15)\n2: unit_convert(@1) GHS->Gp\nANSWER @2",
    "UC-02": "1: unit_convert(210) GHS->Gp\nANSWER @1",
    "UC-03": "1: unit_convert(12) km->m\nANSWER @1",
    "UC-04": "1: unit_convert(3) h->min\nANSWER @1",
    "DEMO-01": "1: percent_decrease(160, 20)\nANSWER @1",
    "DEMO-02": "1: percent_increase(250, 6)\nANSWER @1",
    "DEMO-03": "1: unit_convert(8) kg->g\nANSWER @1",
    "DEMO-04": "1: percent_of(480, 15)\nANSWER @1",
    "DEMO-05": "1: percent_decrease(250, 20)\n2: percent_increase(@1, 4)\nANSWER @2",
    "DEMO-06": "1: percent_decrease(180, 25)\nANSWER @1",
    "MIX-01": "1: multiply(12, 5)\nANSWER @1",
    "MIX-02": "1: add(80, 45)\nANSWER @1",
}


def test_suite_shape_is_frozen() -> None:
    assert len(CASES) == 30
    answerable = [c for c in CASES if c["expected"] != "UNKNOWN"]
    missing = [c for c in CASES if c["expected"] == "UNKNOWN"]
    assert len(answerable) == 24 and len(missing) == 6
    categories = {c["category"] for c in CASES}
    assert categories == {
        "operand-role-binding",
        "percent-stack",
        "unit-conversion",
        "demonstration",
        "plain-arithmetic",
        "missing-information",
    }
    ids = [c["id"] for c in CASES]
    assert len(set(ids)) == 30


def test_cases_are_original_not_reused() -> None:
    v2 = json.loads((REPO / "research/lumi_math/v2/cases.json").read_text())
    v2_prompts = {c["prompt"] for c in v2}
    v2_ids = {c["id"] for c in v2}
    for case in CASES:
        assert case["prompt"] not in v2_prompts
        assert case["id"] not in v2_ids


def test_every_answerable_canonical_plan_meets_its_expectation() -> None:
    for case in CASES:
        if case["expected"] == "UNKNOWN":
            continue
        out = bridge_execute(CANONICAL_PLANS[case["id"]], case)
        assert out["expected_match"] is True, case["id"]
        assert out["operand_roles_ok"] is True, case["id"]
        assert out["verdict"]["incorrect_but_arithmetically_verified"] is False


def test_reviewer_counterexample_is_caught_by_the_v3_bridge() -> None:
    case = next(c for c in CASES if c["id"] == "RB-DISC-01")
    out = bridge_execute("1: percent_decrease(15, 240)\nANSWER @1", case)
    # The reversed plan is arithmetically verified but wrong (-21): the
    # corrected bridge reports BOTH facts now.
    assert out["answer"] == "-21"
    assert out["operand_roles_ok"] is False
    assert out["verdict"]["incorrect_but_arithmetically_verified"] is True
    assert any("15" in r for r in out["role_reasons"])
    assert any("240" in r for r in out["role_reasons"])


def test_closure_recount_agrees_with_corrected_flag() -> None:
    """The reused semantic-closure audit and the corrected per-case flag
    must agree on every wrong arithmetically-verified delivery."""
    case = next(c for c in CASES if c["id"] == "RB-DISC-01")
    swapped = bridge_execute("1: percent_decrease(15, 240)\nANSWER @1", case)
    correct = bridge_execute(CANONICAL_PLANS["RB-DISC-01"], case)
    rows = [
        {"id": "RB-DISC-01", "direct": {"answer": "-21"}, "assisted": swapped},
        {"id": "RB-DISC-01-b", "direct": {"answer": "204"}, "assisted": correct},
    ]
    # The audit matches by case id against the case list; use one row per
    # case id. Re-run with only ids that exist in CASES.
    rows = [{"id": "RB-DISC-01", "direct": {"answer": "-21"}, "assisted": swapped}]
    recount = closure_recount([case], rows)
    assert recount["wrong_arithmetically_verified_ids"] == ["RB-DISC-01"]
    assert recount["missed_by_frozen_counter_ids"] == []


def test_missing_information_abstention_is_preserved() -> None:
    for case in CASES:
        if case["expected"] != "UNKNOWN":
            continue
        out = bridge_execute("UNKNOWN", case)
        assert out["status"] == "model_abstained"
        assert out["expected_match"] is True
        assert out["verdict"]["missing_information_refusal"] is True
