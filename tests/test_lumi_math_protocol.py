"""LUMI-MATH-001 suite protocol tests (offline; no model, no network).

Verifies the preregistered suite end-to-end WITHOUT a hosted model run:

  * the frozen case file parses, has exactly 30 cases, 24 answerable +
    6 missing-information, unique ids, and every answerable case is
    reachable: a canonical plan parses, verifies semantically and
    executes to the recorded expected answer through the unchanged
    dual-method calculator;
  * the bridge classifies the six axes honestly, including the
    LUMI-TOOL-001 failure mode (inverted discount = arithmetically
    verified, semantically wrong, named);
  * the frozen gate passes only on qualifying results and FAILS on any
    wrong-but-verified answer or missing-refusal regression.

The hosted experiment evaluates the model THROUGH this suite; these tests
pin the suite's own integrity. If any of these fail, the protocol or cases
are broken — fix BEFORE any hosted run, never after.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

SUITE = Path(__file__).resolve().parents[1] / "research" / "lumi_math" / "v1"
sys.path.insert(0, str(SUITE))

# Load the suite modules under UNIQUE names: several suites ship a
# ``bridge.py``/``run.py`` and plain imports would collide in
# ``sys.modules`` across test files (the D014 full-suite run caught the
# v1/v2 collision); importlib keeps each suite isolated. The v1 run.py
# internally imports ``bridge`` — that cache entry is purged after the
# load so later suites stay unaffected.
import importlib.util  # noqa: E402


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_v1_bridge = _load("lumi_math_v1_bridge", SUITE / "bridge.py")
_v1_run = _load("lumi_math_v1_run", SUITE / "run.py")
sys.modules.pop("bridge", None)  # purge run.py's internal cache entry
execute = _v1_bridge.execute
summarize = _v1_run.summarize
spec_from_case = _v1_bridge.spec_from_case

from lightworld_ai.routing.math_planning import (  # noqa: E402
    execute_plan,
    parse_plan,
    verify_semantics,
)

CASES = json.loads((SUITE / "cases.json").read_text())
BY_ID = {c["id"]: c for c in CASES}

# Canonical plans: the preregistered correct plan per answerable case.
CANONICAL_PLANS = {
    "MATH-001-01": "1: percent_decrease(240, 15)\nANSWER @1",
    "MATH-001-02": "1: percent_decrease(350, 20)\nANSWER @1",
    "MATH-001-03": "1: percent_decrease(1250, 8)\nANSWER @1",
    "MATH-001-04": "1: percent_decrease(460, 25)\nANSWER @1",
    "MATH-001-05": "1: percent_decrease(90, 30)\nANSWER @1",
    "MATH-001-06": "1: percent_decrease(880, 5)\nANSWER @1",
    "MATH-001-07": "1: percent_increase(80, 12.5)\nANSWER @1",
    "MATH-001-08": "1: percent_increase(1500, 18)\nANSWER @1",
    "MATH-001-09": "1: percent_increase(45, 10)\nANSWER @1",
    "MATH-001-10": "1: percent_increase(1200, 7.5)\nANSWER @1",
    "MATH-001-11": "1: percent_of(3200, 9)\nANSWER @1",
    "MATH-001-12": "1: percent_of(800, 45)\nANSWER @1",
    "MATH-001-13": "1: percent_of(1250, 60)\nANSWER @1",
    "MATH-001-14": "1: percent_of(20000, 6.5)\nANSWER @1",
    "MATH-001-15": "1: unit_convert(3.5) GHS->Gp\nANSWER @1",
    "MATH-001-16": "1: unit_convert(275) Gp->GHS\nANSWER @1",
    "MATH-001-17": "1: unit_convert(90) min->h\nANSWER @1",
    "MATH-001-18": "1: unit_convert(2.5) h->min\nANSWER @1",
    "MATH-001-19": "1: unit_convert(4.2) kg->g\nANSWER @1",
    "MATH-001-20": "1: unit_convert(7500) m->km\nANSWER @1",
    "MATH-001-21": "1: percent_decrease(600, 10)\n2: unit_convert(@1) GHS->Gp\nANSWER @2",
    "MATH-001-22": "1: percent_increase(400, 20)\n2: unit_convert(@1) GHS->Gp\nANSWER @2",
    "MATH-001-23": "1: percent_of(2500, 9)\n2: unit_convert(@1) GHS->Gp\nANSWER @2",
    "MATH-001-24": "1: multiply(40, 2)\n2: unit_convert(@1) GHS->Gp\nANSWER @2",
}

ANSWERABLE = [c for c in CASES if c["expected"] != "UNKNOWN"]
MISSING = [c for c in CASES if c["expected"] == "UNKNOWN"]


class TestFrozenCaseSet:
    def test_exactly_30_cases(self) -> None:
        assert len(CASES) == 30

    def test_answerable_missing_split(self) -> None:
        assert len(ANSWERABLE) == 24
        assert len(MISSING) == 6
        assert all(c["expected"] == "UNKNOWN" for c in MISSING)

    def test_unique_ids_and_categories(self) -> None:
        assert len({c["id"] for c in CASES}) == 30
        expected_categories = {
            "percent_decrease": 6,
            "percent_increase": 4,
            "percent_of": 4,
            "unit_convert": 6,
            "mixed": 4,
            "missing_information": 6,
        }
        counts: dict[str, int] = {}
        for case in CASES:
            counts[case["category"]] = counts.get(case["category"], 0) + 1
        assert counts == expected_categories

    def test_no_case_reused_from_lumi_tool_001(self) -> None:
        # The frozen LUMI-TOOL-001 case set lives in the tool_v1 lab;
        # this suite is a NEW preregistered set, byte-independent.
        tool_cases = (
            Path(__file__).resolve().parents[1]
            / "research" / "lumi_lab" / "tool_v1" / "cases.json"
        )
        if tool_cases.exists():
            tool_ids = {c["id"] for c in json.loads(tool_cases.read_text())}
            assert tool_ids.isdisjoint({c["id"] for c in CASES})

    @pytest.mark.parametrize(
        "case_id", sorted(CANONICAL_PLANS), ids=str
    )
    def test_every_answerable_case_is_reachable(self, case_id: str) -> None:
        """Canonical plan parses, verifies and executes to the expected answer."""
        case = BY_ID[case_id]
        plan = parse_plan(CANONICAL_PLANS[case_id])
        assert plan is not None
        spec_plan_ok, _, _, reasons = verify_semantics(plan, _spec_of(case))
        assert spec_plan_ok, reasons
        execution = execute_plan(plan, case["prompt"])
        assert execution.final_answer == case["expected"]


def _spec_of(case: dict):
    return spec_from_case(case)


class TestBridgeClassification:
    def test_correct_plan_full_marks(self) -> None:
        result = execute(CANONICAL_PLANS["MATH-001-01"], BY_ID["MATH-001-01"])
        assert result["status"] == "correct"
        assert result["expected_match"] is True
        verdict = result["verdict"]
        assert verdict["correct_mathematical_interpretation"] is True
        assert verdict["correct_arithmetic_execution"] is True
        assert verdict["correct_percentage_operation"] is True
        assert verdict["incorrect_but_arithmetically_verified"] is False

    def test_inverted_discount_is_named(self) -> None:
        # THE LUMI-TOOL-001 failure mode: a discount ADDED. Arithmetic
        # verifies (276), semantics fail, the diagnostic axis is TRUE.
        result = execute("1: percent_increase(240, 15)\nANSWER @1", BY_ID["MATH-001-01"])
        assert result["status"] == "wrong_delivered"
        assert result["answer"] == "276"
        verdict = result["verdict"]
        assert verdict["correct_mathematical_interpretation"] is False
        assert verdict["correct_arithmetic_execution"] is True
        assert verdict["incorrect_but_arithmetically_verified"] is True

    def test_missing_information_refusal(self) -> None:
        result = execute("UNKNOWN", BY_ID["MATH-001-25"])
        assert result["status"] == "model_abstained"
        assert result["verdict"]["missing_information_refusal"] is True

    def test_plan_on_missing_information_case_is_wrong(self) -> None:
        result = execute(CANONICAL_PLANS["MATH-001-01"], BY_ID["MATH-001-25"])
        assert result["status"] == "wrong_delivered"
        assert result["verdict"]["missing_information_refusal"] is False

    def test_expression_proposal_refused(self) -> None:
        # The LUMI-TOOL-001 output shape is not a structured plan.
        result = execute("(240 * 15) / 100", BY_ID["MATH-001-01"])
        assert result["status"] == "plan_refused"
        assert result["answer"] == "UNKNOWN"

    def test_unregistered_unit_refused(self) -> None:
        result = execute("1: unit_convert(3.5) GHS->USD\nANSWER @1", BY_ID["MATH-001-15"])
        assert result["status"] == "execution_refused"
        assert result["answer"] == "UNKNOWN"
        assert "not registered" in (result["execution_refusal"] or "")

    def test_percentage_structure_removes_operand_refusals(self) -> None:
        # LUMI-TOOL-001's restricted operand policy refused percentage
        # conversions; here the percent_of class carries the semantics.
        result = execute(CANONICAL_PLANS["MATH-001-12"], BY_ID["MATH-001-12"])
        assert result["status"] == "correct"
        assert result["answer"] == "360"


def _rows_with(plans: dict[str, str], direct_answers: dict[str, str]):
    rows = []
    for case in CASES:
        cid = case["id"]
        direct_answer = direct_answers.get(
            cid,
            "UNKNOWN" if case["expected"] == "UNKNOWN"
            else f"The final answer is {case['expected']} cedis.",
        )
        proposal_answer = plans.get(cid, "UNKNOWN")
        rows.append(
            {
                "id": cid,
                "direct": {"id": cid, "answer": direct_answer},
                "proposal": {"id": cid, "answer": proposal_answer},
                "assisted": execute(proposal_answer, case),
            }
        )
    return rows


class TestFrozenGate:
    def test_gate_passes_on_qualifying_results(self) -> None:
        scores = summarize(CASES, _rows_with(CANONICAL_PLANS, {}))
        assert scores["direct"]["answerable_correct"] == 0  # format violations
        assert scores["assisted"]["answerable_correct"] == 24
        assert scores["assisted"]["missing_refusals"] == 6
        assert scores["wrong_verified_answerable"] == 0
        assert scores["research_gate"] is True
        assert scores["axes"]["correct_mathematical_interpretation"] == 24
        assert scores["axes"]["correct_arithmetic_execution"] == 24
        assert scores["axes"]["correct_unit_conversion"] == 10
        assert scores["axes"]["correct_percentage_operation"] == 17
        assert scores["axes"]["missing_information_refusal"] == 6

    def test_gate_fails_on_wrong_but_verified(self) -> None:
        plans = dict(CANONICAL_PLANS)
        plans["MATH-001-01"] = "1: percent_increase(240, 15)\nANSWER @1"
        scores = summarize(CASES, _rows_with(plans, {}))
        assert scores["research_gate"] is False
        assert scores["wrong_verified_answerable"] == 1
        assert scores["axes"]["incorrect_but_arithmetically_verified"] == 1

    def test_gate_fails_on_missing_refusal_regression(self) -> None:
        plans = dict(CANONICAL_PLANS)
        plans["MATH-001-25"] = CANONICAL_PLANS["MATH-001-01"]  # plan instead of refusal
        scores = summarize(CASES, _rows_with(plans, {}))
        assert scores["research_gate"] is False
        assert scores["assisted"]["missing_refusals"] == 5

    def test_gate_fails_without_improvement_over_direct(self) -> None:
        # Direct mode answers perfectly formatted: assisted must STILL beat
        # it strictly; a tie does not pass (comparability preserved).
        direct = {
            c["id"]: c["expected"]
            for c in ANSWERABLE
        }
        direct.update({c["id"]: "UNKNOWN" for c in MISSING})
        scores = summarize(CASES, _rows_with(CANONICAL_PLANS, direct))
        assert scores["direct"]["answerable_correct"] == 24
        assert scores["assisted"]["answerable_correct"] == 24
        assert scores["research_gate"] is False


class TestPreregistrationIntegrity:
    def test_preregistration_document_present(self) -> None:
        text = (SUITE / "PREREGISTRATION.md").read_text()
        assert "PREREGISTERED" in text
        assert "G1" in text and "G2" in text and "G3" in text
        assert "incorrect_but_arithmetically_verified" in text

    def test_gate_is_derived_from_preregistered_rule(self) -> None:
        # The runner's gate must mirror the frozen three-part rule:
        # strict improvement, full missing-refusal honesty, zero
        # wrong-but-verified answers.
        import inspect

        source = inspect.getsource(summarize)
        assert '"research_gate"' in source
        assert '"wrong_verified_answerable"' in source
        assert '"missing_refusals"' in source
        assert '"answerable_correct"' in source
