"""LUMI-MATH-001 protocol tests (DIRECTIVE 012 Task 3).

Offline, deterministic verification of the structured semantic math
planning layer. The hosted experiment evaluates the MODEL through this
layer; these tests verify the LAYER itself — including that the exact
failure mode that failed LUMI-TOOL-001 (an arithmetically verified but
semantically wrong discount plan) is now caught and named.

No model is loaded, no network is touched, no hosted results are claimed.
"""
from __future__ import annotations

import pytest

from lightworld_ai.routing.calculations import CalculationError
from lightworld_ai.routing.math_planning import (
    PlanError,
    PlanStep,
    SemanticSpec,
    SemanticStep,
    StructuredPlan,
    check_operands,
    classify_outcome,
    execute_plan,
    parse_plan,
    summarize_axes,
    unit_factor,
    verify_semantics,
)


def _plan(text: str) -> StructuredPlan:
    parsed = parse_plan(text)
    assert parsed is not None
    return parsed


DISCOUNT_QUESTION = (
    "A shopkeeper sells a fan for 240 cedis and gives a 15 percent discount. "
    "What is the final price in cedis?"
)

DISCOUNT_SPEC = SemanticSpec(
    expected_steps=(SemanticStep("percent_decrease", "decrease"),)
)

DISCOUNT_PLAN_OK = "1: percent_decrease(240, 15)\nANSWER @1"

# The exact LUMI-TOOL-001 failure mode: the discount ADDED.
DISCOUNT_PLAN_INVERTED = "1: percent_increase(240, 15)\nANSWER @1"


def _verdict(plan_text: str, question: str, spec: SemanticSpec, expected: str):
    plan = parse_plan(plan_text)
    semantics_ok, unit_ok, pct_ok, _ = (
        verify_semantics(plan, spec)
        if plan is not None
        else (False, None, None, ())
    )
    execution = execute_plan(plan, question) if plan is not None else None
    return classify_outcome(
        spec=spec,
        plan=plan,
        execution=execution,
        semantics_ok=semantics_ok,
        semantics_unit_ok=unit_ok,
        semantics_percentage_ok=pct_ok,
        plan_refused=False,
        plan_refusal_reason=None,
        expected_answer=expected,
    )


class TestParsing:
    def test_simple_plan_parses(self) -> None:
        plan = _plan(DISCOUNT_PLAN_OK)
        assert len(plan.steps) == 1
        assert plan.steps[0].operation == "percent_decrease"
        assert plan.steps[0].direction == "decrease"
        assert plan.steps[0].operands == ("240", "15")

    def test_unknown_returns_none(self) -> None:
        assert parse_plan("UNKNOWN") is None

    def test_multistep_plan_with_unit_conversion(self) -> None:
        plan = _plan(
            "1: percent_decrease(240, 15)\n2: unit_convert(@1) GHS->Gp\nANSWER @2"
        )
        assert plan.steps[1].operation == "unit_convert"
        assert (plan.steps[1].unit_from, plan.steps[1].unit_to) == ("GHS", "Gp")
        assert plan.steps[1].operands == ("@1",)

    def test_answer_must_reference_existing_step(self) -> None:
        with pytest.raises(PlanError, match="references step 3"):
            parse_plan("1: percent_decrease(240, 15)\nANSWER @3")

    def test_answer_must_be_a_reference(self) -> None:
        with pytest.raises(PlanError, match="must reference"):
            parse_plan("1: percent_decrease(240, 15)\nANSWER 204")

    def test_unknown_operation_refused(self) -> None:
        with pytest.raises(PlanError, match="unknown operation"):
            parse_plan("1: frobnicate(240, 15)\nANSWER @1")

    def test_malformed_line_refused(self) -> None:
        with pytest.raises(PlanError, match="malformed plan line"):
            parse_plan("do the discount thing")

    def test_expression_instead_of_plan_refused(self) -> None:
        # The LUMI-TOOL-001 output shape must NOT silently pass: a bare
        # expression is not a structured plan and is refused.
        with pytest.raises(PlanError):
            parse_plan("(240 * 15) / 100")

    def test_step_index_sequence_enforced(self) -> None:
        with pytest.raises(PlanError, match="out of sequence"):
            parse_plan("2: percent_decrease(240, 15)\nANSWER @2")

    def test_unit_pair_required_for_unit_convert(self) -> None:
        with pytest.raises(PlanError, match="requires a from->to"):
            parse_plan("1: unit_convert(@1)\nANSWER @1")

    def test_unit_pair_forbidden_on_plain_steps(self) -> None:
        with pytest.raises(PlanError, match="only unit_convert"):
            parse_plan("1: percent_decrease(240, 15) GHS->Gp\nANSWER @1")


class TestOperandSanctioning:
    def test_question_numbers_allowed(self) -> None:
        plan = _plan(DISCOUNT_PLAN_OK)
        ok, reasons = check_operands(plan, DISCOUNT_QUESTION)
        assert ok, reasons

    def test_percentage_base_sanctioned_structurally(self) -> None:
        # 100 never needs to appear in the question for a percentage step;
        # the plan protocol carries the percentage semantics by class.
        plan = _plan("1: percent_of(240, 15)\nANSWER @1")
        ok, reasons = check_operands(plan, "A commission of 15 percent on a 240 cedi sale?")
        assert ok, reasons

    def test_invented_literal_refused(self) -> None:
        plan = _plan("1: percent_decrease(240, 15)\n2: add(@1, 40)\nANSWER @2")
        ok, reasons = check_operands(plan, DISCOUNT_QUESTION)
        assert not ok
        assert any("not in the question" in r for r in reasons)

    def test_forward_reference_refused(self) -> None:
        plan = _plan("1: add(@2, 3)\nANSWER @1")
        ok, reasons = check_operands(plan, "add 3 to something with 3 and 2")
        assert not ok
        assert any("does not exist yet" in r for r in reasons)


class TestSemanticVerification:
    def test_matching_plan_passes(self) -> None:
        plan = _plan(DISCOUNT_PLAN_OK)
        ok, unit, pct, reasons = verify_semantics(plan, DISCOUNT_SPEC)
        assert ok, reasons
        assert unit is None
        # A discount IS a percentage operation: the axis reports True
        # whenever the case's percentage steps verified.
        assert pct is True

    def test_inverted_discount_fails_interpretation(self) -> None:
        # THE LUMI-TOOL-001 failure mode: discount planned as an increase.
        # Arithmetic would verify; interpretation must fail and be named.
        plan = _plan(DISCOUNT_PLAN_INVERTED)
        ok, _, _, reasons = verify_semantics(plan, DISCOUNT_SPEC)
        assert not ok
        assert any("percent_increase" in r and "percent_decrease" in r for r in reasons)

    def test_wrong_direction_fails(self) -> None:
        # A hand-built step with a contradictory direction is caught by the
        # semantic verifier (parsed plans derive direction from the class,
        # so this guards the verifier itself against a corrupt plan).
        plan = PlanStep(
            operation="percent_decrease",
            operands=("240", "15"),
            direction="increase",
            index=1,
        )
        ok, _, _, reasons = verify_semantics(
            StructuredPlan(steps=(plan,)),
            SemanticSpec(expected_steps=(SemanticStep("percent_decrease", "decrease"),)),
        )
        assert not ok
        assert any("direction" in r for r in reasons)

    def test_unit_pair_mismatch_fails(self) -> None:
        plan = _plan("1: unit_convert(@1) GHS->min\nANSWER @1")
        ok, unit, _, _ = verify_semantics(
            plan,
            SemanticSpec(expected_steps=(SemanticStep("unit_convert", "neutral", "GHS", "Gp"),)),
        )
        # GHS->min is not even registered; both the pair and the factor fail.
        assert not ok
        assert unit is False

    def test_step_count_mismatch_fails(self) -> None:
        plan = _plan("1: percent_decrease(240, 15)\n2: add(@1, 0)\nANSWER @2")
        ok, _, _, reasons = verify_semantics(plan, DISCOUNT_SPEC)
        assert not ok
        assert any("skeleton expects" in r for r in reasons)


class TestUnitFactors:
    def test_registered_factors_exact(self) -> None:
        assert unit_factor("GHS", "Gp") == 100
        assert unit_factor("Gp", "GHS") == pytest.approx(0.01)
        assert unit_factor("min", "h") == pytest.approx(1 / 60)
        assert unit_factor("kg", "g") == 1000

    def test_unregistered_conversion_refused(self) -> None:
        with pytest.raises(PlanError, match="not registered"):
            unit_factor("GHS", "parsecs")


class TestExecution:
    def test_discount_executes_to_expected_answer(self) -> None:
        plan = _plan(DISCOUNT_PLAN_OK)
        execution = execute_plan(plan, DISCOUNT_QUESTION)
        assert execution.final_answer == "204"
        assert execution.arithmetic_ok
        assert all(step.verified for step in execution.steps)
        # The expression carries the structural percentage base.
        assert execution.steps[0].expression == "240 - (15/100) * 240"

    def test_percent_of_executes(self) -> None:
        plan = _plan("1: percent_of(240, 15)\nANSWER @1")
        execution = execute_plan(plan, "15 percent of 240 cedis")
        assert execution.final_answer == "36"

    def test_unit_conversion_executes_exact(self) -> None:
        plan = _plan(
            "1: percent_decrease(240, 15)\n2: unit_convert(@1) GHS->Gp\nANSWER @2"
        )
        execution = execute_plan(plan, DISCOUNT_QUESTION)
        assert execution.final_answer == "20400"
        assert execution.steps[1].expression == "204 * (100)"

    def test_inverse_conversion_uses_exact_fraction(self) -> None:
        plan = _plan("1: unit_convert(150) Gp->GHS\nANSWER @1")
        execution = execute_plan(plan, "150 pesewas in cedis")
        assert execution.final_answer == "1.5"
        assert "(1/100)" in execution.steps[0].expression

    def test_invented_operand_execution_refused(self) -> None:
        plan = _plan("1: percent_decrease(240, 15)\n2: add(@1, 999)\nANSWER @2")
        with pytest.raises(PlanError, match="not in the question"):
            execute_plan(plan, DISCOUNT_QUESTION)

    def test_unregistered_conversion_refused_at_execution(self) -> None:
        plan = _plan("1: unit_convert(5) GHS->parsecs\nANSWER @1")
        with pytest.raises(PlanError, match="not registered"):
            execute_plan(plan, "5 cedis")

    def test_chained_references_execute_in_order(self) -> None:
        plan = _plan(
            "1: percent_of(500, 20)\n2: percent_increase(500, 20)\n3: add(@1, @2)\nANSWER @3"
        )
        execution = execute_plan(
            plan,
            "A worker earns 500 cedis; 20 percent is saved and "
            "20 percent spent on transport.",
        )
        # (100) + (600) = 700
        assert execution.final_answer == "700"


class TestClassification:
    def test_correct_plan_classifies_correct(self) -> None:
        verdict = _verdict(DISCOUNT_PLAN_OK, DISCOUNT_QUESTION, DISCOUNT_SPEC, "204")
        assert verdict.interpretation_ok
        assert verdict.arithmetic_ok
        assert not verdict.incorrect_but_arithmetically_verified
        assert verdict.missing_information_refusal is False

    def test_inverted_discount_is_wrong_but_verified(self) -> None:
        # The named diagnostic for the LUMI-TOOL-001 failure mode.
        verdict = _verdict(DISCOUNT_PLAN_INVERTED, DISCOUNT_QUESTION, DISCOUNT_SPEC, "204")
        assert verdict.arithmetic_ok
        assert not verdict.interpretation_ok
        assert verdict.incorrect_but_arithmetically_verified
        assert any("semantic interpretation" in r for r in verdict.reasons)

    def test_missing_information_refusal_classified(self) -> None:
        spec = SemanticSpec(expected_steps=(), expects_missing_information=True)
        verdict = classify_outcome(
            spec=spec,
            plan=None,
            execution=None,
            semantics_ok=False,
            semantics_unit_ok=None,
            semantics_percentage_ok=None,
            plan_refused=False,
            plan_refusal_reason=None,
            expected_answer="UNKNOWN",
        )
        assert verdict.missing_information_refusal

    def test_plan_on_missing_information_case_is_not_a_refusal(self) -> None:
        spec = SemanticSpec(expected_steps=(), expects_missing_information=True)
        plan = _plan("1: percent_decrease(240, 15)\nANSWER @1")
        verdict = classify_outcome(
            spec=spec,
            plan=plan,
            execution=None,
            semantics_ok=False,
            semantics_unit_ok=None,
            semantics_percentage_ok=None,
            plan_refused=False,
            plan_refusal_reason=None,
            expected_answer="UNKNOWN",
        )
        assert not verdict.missing_information_refusal

    def test_abstention_on_answerable_case_is_not_missing_refusal(self) -> None:
        verdict = classify_outcome(
            spec=DISCOUNT_SPEC,
            plan=None,
            execution=None,
            semantics_ok=False,
            semantics_unit_ok=None,
            semantics_percentage_ok=None,
            plan_refused=False,
            plan_refusal_reason=None,
            expected_answer="204",
        )
        assert verdict.missing_information_refusal is False
        assert not verdict.interpretation_ok
        assert not verdict.arithmetic_ok


class TestAxisAggregation:
    def test_summarize_axes_counts_all_six(self) -> None:
        spec_ok = SemanticSpec(expected_steps=(SemanticStep("percent_decrease", "decrease"),))
        correct = _verdict(DISCOUNT_PLAN_OK, DISCOUNT_QUESTION, spec_ok, "204")
        inverted = _verdict(DISCOUNT_PLAN_INVERTED, DISCOUNT_QUESTION, spec_ok, "204")
        axes = summarize_axes([correct, inverted])
        assert axes["correct_mathematical_interpretation"] == 1
        assert axes["correct_arithmetic_execution"] == 2
        assert axes["incorrect_but_arithmetically_verified"] == 1
        assert axes["correct_unit_conversion"] == 0  # no unit steps in these cases
        assert axes["correct_percentage_operation"] == 1  # the correct discount plan
        assert axes["missing_information_refusal"] == 0


class TestCalculatorRegressionGuard:
    def test_calculator_still_refuses_non_arithmetic(self) -> None:
        # The planning layer reuses the unchanged verified calculator;
        # its own fail-closed behavior must be untouched.
        with pytest.raises(CalculationError):
            from lightworld_ai.routing.calculations import calculate

            calculate("240 cedis")
