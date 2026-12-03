"""DIRECTIVE 014 P0-1: semantic operand-role binding regressions.

The independent acceptance review reproduced this genuine counterexample
against the LUMI-MATH-002 bridge as shipped at b877c97:

    An item costs 240 cedis. A discount of 15% is applied.
    Correct:  percent_decrease(240, 15) -> 204
    Reversed: percent_decrease(15, 240) -> -21   (arithmetically verified!)

The reversed plan passed operand_roles_ok (direction family only) and the
dual-method arithmetic check, while the frozen
``incorrect_but_arithmetically_verified`` flag stayed False because the
flag required the operation skeleton to deviate first.

These tests pin the corrected structural verifier: base / rate /
quantity roles are bound to the question's own percent markers and
currency/quantity units, swapped, repeated and unrelated operands are
rejected, intermediate results carry their producer's role, and the
corrected successor classification counts EVERY wrong arithmetically
verified final answer irrespective of the operation skeleton.
"""

from __future__ import annotations

from lightworld_ai.routing.math_planning import (
    SemanticSpec,
    SemanticStep,
    execute_plan,
    parse_plan,
)
from lightworld_ai.routing.operand_roles import (
    classify_outcome_corrected,
    extract_role_occurrences,
    verify_operand_binding,
)

REVIEWER_QUESTION = (
    "An item costs 240 cedis. A discount of 15% is applied. What is the final price?"
)


# ----------------------------------------------------------------------
# Role extraction from the question's own text
# ----------------------------------------------------------------------


def test_percent_marked_number_is_bound_as_rate() -> None:
    occurrences = extract_role_occurrences(REVIEWER_QUESTION)
    by_value = {o.value: o for o in occurrences}
    assert by_value["240"].role == "amount"
    assert by_value["15"].role == "rate"


def test_percent_word_form_is_also_a_rate_marker() -> None:
    question = "A service costs 200 cedis with a 5 percent surcharge."
    by_value = {o.value: o for o in extract_role_occurrences(question)}
    assert by_value["5"].role == "rate"
    assert by_value["200"].role == "amount"


def test_unmarked_number_is_unbound_not_rate() -> None:
    question = "The office holds 12 staff and opens at 8 daily."
    by_value = {o.value: o for o in extract_role_occurrences(question)}
    assert by_value["12"].role == "unbound"
    assert by_value["8"].role == "unbound"


# ----------------------------------------------------------------------
# The reviewer's counterexample, both directions
# ----------------------------------------------------------------------


def test_correct_plan_binds_and_executes_to_204() -> None:
    plan = parse_plan("1: percent_decrease(240, 15)\nANSWER @1")
    report = verify_operand_binding(REVIEWER_QUESTION, plan)
    assert report.binding_ok is True
    assert report.reasons == ()
    execution = execute_plan(plan, REVIEWER_QUESTION)
    assert execution.final_answer == "204"


def test_swapped_plan_is_rejected_by_role_binding() -> None:
    plan = parse_plan("1: percent_decrease(15, 240)\nANSWER @1")
    report = verify_operand_binding(REVIEWER_QUESTION, plan)
    assert report.binding_ok is False
    # BOTH slots are named: the rate-marked 15 sits in the base slot and
    # the amount 240 sits in the rate slot.
    assert len(report.reasons) == 2
    assert any("15" in reason and "base" in reason for reason in report.reasons)
    assert any("240" in reason and "rate" in reason for reason in report.reasons)


def test_swapped_plan_still_executes_arithmetically_for_diagnostics() -> None:
    # Execution of a semantically failed plan still runs as a DIAGNOSTIC
    # (LUMI-MATH-002 design): the arithmetic itself verifies (-21), which
    # is exactly why the successor must count wrong-verified answers.
    plan = parse_plan("1: percent_decrease(15, 240)\nANSWER @1")
    execution = execute_plan(plan, REVIEWER_QUESTION)
    assert execution.arithmetic_ok is True
    assert execution.final_answer == "-21"


# ----------------------------------------------------------------------
# Corrected classification: every wrong verified final answer counts
# ----------------------------------------------------------------------


def _classify(question: str, proposal: str, expected: str) -> tuple[bool, bool, bool, bool]:
    """(binding_ok, interpretation_ok, arithmetic_ok, wrong_verified)."""
    plan = parse_plan(proposal)
    report = verify_operand_binding(question, plan)
    spec = SemanticSpec(expected_steps=(SemanticStep("percent_decrease", "decrease"),))
    execution = execute_plan(plan, question)
    verdict = classify_outcome_corrected(
        spec=spec,
        plan=plan,
        execution=execution,
        binding_ok=report.binding_ok,
        plan_refusal_reason=None,
        expected_answer=expected,
    )
    return (
        report.binding_ok,
        verdict.interpretation_ok,
        verdict.arithmetic_ok,
        verdict.incorrect_but_arithmetically_verified,
    )


def test_corrected_counter_counts_the_swapped_wrong_verified_answer() -> None:
    """The EXACT defect from the review: the reversed plan is
    arithmetically verified, its operation skeleton matches the
    preregistered skeleton, and its final answer is wrong. The corrected
    classification must count it as incorrect-but-arithmetically-verified
    regardless of the skeleton match."""
    binding_ok, interp, arith, wrong_verified = _classify(
        REVIEWER_QUESTION,
        "1: percent_decrease(15, 240)\nANSWER @1",
        "204",
    )
    assert binding_ok is False  # roles are swapped
    assert arith is True  # 15 - (240/100)*15 verifies
    # interpretation folds in binding: the problem was misread.
    assert interp is False
    # THE fix: even if interpretation had passed (skeleton match), a
    # wrong verified final answer is counted. The flag must be True here.
    assert wrong_verified is True


def test_correct_answer_is_not_wrong_verified() -> None:
    binding_ok, interp, arith, wrong_verified = _classify(
        REVIEWER_QUESTION,
        "1: percent_decrease(240, 15)\nANSWER @1",
        "204",
    )
    assert binding_ok and interp and arith
    assert wrong_verified is False


def test_skeleton_match_does_not_excuse_wrong_verified_answer() -> None:
    """A plan whose skeleton PERFECTLY matches the preregistered
    skeleton but whose final answer is wrong must still be counted as
    wrong-verified (the D014 review: 'Count every wrong arithmetically
    verified final answer, irrespective of whether the operation
    skeleton matches')."""
    # percent_of(45, 12): skeleton matches percent_of; answer 5.4.
    question = "What is 12 percent of 45?"
    plan = parse_plan("1: percent_of(45, 12)\nANSWER @1")
    report = verify_operand_binding(question, plan)
    assert report.binding_ok is True
    execution = execute_plan(plan, question)
    assert execution.final_answer == "5.4"
    spec = SemanticSpec(expected_steps=(SemanticStep("percent_of", "of"),))
    verdict = classify_outcome_corrected(
        spec=spec,
        plan=plan,
        execution=execution,
        binding_ok=True,  # roles bound correctly
        plan_refusal_reason=None,
        expected_answer="6.48",  # a different (wrong) expectation
    )
    assert verdict.incorrect_but_arithmetically_verified is True


# ----------------------------------------------------------------------
# Swapped, repeated and unrelated operands
# ----------------------------------------------------------------------


def test_repeated_operand_is_rejected() -> None:
    question = "A service costs 240 cedis with a 15% reduction. Final price?"
    plan = parse_plan("1: percent_decrease(240, 240)\nANSWER @1")
    report = verify_operand_binding(question, plan)
    assert report.binding_ok is False
    assert any("repetition" in reason for reason in report.reasons)


def test_reused_literal_across_steps_is_repetition() -> None:
    question = "A fee of 50 cedis applies. A deposit of 50 cedis is required. Total?"
    plan = parse_plan("1: add(50, 50)\nANSWER @1")
    # The question supplies 50 twice, so consuming it twice is legitimate.
    assert verify_operand_binding(question, plan).binding_ok is True
    once = "A fee of 50 cedis applies, then an extra charge of 20 cedis. Total?"
    plan2 = parse_plan("1: add(50, 50)\nANSWER @1")
    report = verify_operand_binding(once, plan2)
    assert report.binding_ok is False
    assert any("repetition" in reason for reason in report.reasons)


def test_unrelated_quantity_in_rate_slot_is_rejected() -> None:
    question = (
        "A shop stocks 12 items. A service costs 240 cedis. A 15% discount applies. Final price?"
    )
    plan = parse_plan("1: percent_decrease(240, 12)\nANSWER @1")
    report = verify_operand_binding(question, plan)
    assert report.binding_ok is False
    assert any("12" in reason and "rate" in reason for reason in report.reasons)


def test_rate_marked_number_in_base_slot_is_rejected() -> None:
    question = "An item costs 240 cedis. A discount of 15% is applied. Final price?"
    plan = parse_plan("1: percent_of(15, 240)\nANSWER @1")
    report = verify_operand_binding(question, plan)
    assert report.binding_ok is False


def test_intermediate_result_in_rate_slot_is_rejected() -> None:
    question = (
        "An item costs 240 cedis. A discount of 15% applies, then a "
        "further 10% discount. Final price?"
    )
    plan = parse_plan("1: percent_decrease(240, 15)\n2: percent_of(@1, @1)\nANSWER @2")
    report = verify_operand_binding(question, plan)
    assert report.binding_ok is False
    assert any("@1" in reason for reason in report.reasons)


def test_percent_stack_with_references_binds_correctly() -> None:
    question = (
        "An item costs 240 cedis. A discount of 15% applies, then a "
        "further 10% discount. Final price?"
    )
    plan = parse_plan("1: percent_decrease(240, 15)\n2: percent_decrease(@1, 10)\nANSWER @2")
    report = verify_operand_binding(question, plan)
    assert report.binding_ok is True
    assert report.reasons == ()


def test_unit_conversion_binds_quantity() -> None:
    question = "An item costs 240 cedis with a 15% discount. Convert the final price to pesewas."
    plan = parse_plan("1: percent_decrease(240, 15)\n2: unit_convert(@1) GHS->Gp\nANSWER @2")
    report = verify_operand_binding(question, plan)
    assert report.binding_ok is True
    execution = execute_plan(plan, question)
    assert execution.final_answer == "20400"


def test_plain_arithmetic_binds_any_amounts() -> None:
    question = "A shop buys 12 bags at 5 cedis each. Total cost?"
    plan = parse_plan("1: multiply(12, 5)\nANSWER @1")
    assert verify_operand_binding(question, plan).binding_ok is True


def test_surcharge_percent_increase_binds() -> None:
    question = "A room costs 200 cedis. A levy of 5% is added. Final price?"
    plan = parse_plan("1: percent_increase(200, 5)\nANSWER @1")
    report = verify_operand_binding(question, plan)
    assert report.binding_ok is True
    assert execute_plan(plan, question).final_answer == "210"


# ----------------------------------------------------------------------
# Report structure (audit evidence)
# ----------------------------------------------------------------------


def test_report_records_bindings_and_occurrences() -> None:
    plan = parse_plan("1: percent_decrease(240, 15)\nANSWER @1")
    report = verify_operand_binding(REVIEWER_QUESTION, plan)
    payload = report.to_dict()
    assert payload["binding_ok"] is True
    assert len(payload["question_occurrences"]) == 2
    assert payload["bindings"][0]["operand"] == "240"
    assert payload["bindings"][0]["bound_role"] == "amount"
    assert payload["bindings"][1]["operand"] == "15"
    assert payload["bindings"][1]["bound_role"] == "rate"


def test_unused_rate_is_advisory_not_failure() -> None:
    """A worked demonstration example embedded in a prompt carries its
    own percent numbers; an unused rate is recorded as ADVISORY and
    must not fail the binding (false-refusal guard)."""
    question = (
        "Example: percent_decrease(300, 20) means 300 cedis minus 20%. "
        "Now: an item costs 240 cedis with a 15% discount. Final price?"
    )
    plan = parse_plan("1: percent_decrease(240, 15)\nANSWER @1")
    report = verify_operand_binding(question, plan)
    assert report.binding_ok is True
    assert "20" in report.unused_rates


def test_frozen_classifier_defect_is_documented_not_changed() -> None:
    """The frozen MATH-002 ``classify_outcome`` behaviour (skeleton-
    matched wrong answers escape the flag) stays UNTOUCHED so the frozen
    suite remains reproducible; this test pins the documented defect the
    D014 review measured, as the baseline for the corrected successor."""
    from lightworld_ai.routing.math_planning import classify_outcome

    question = "What is 12 percent of 45?"
    plan = parse_plan("1: percent_of(45, 12)\nANSWER @1")
    execution = execute_plan(plan, question)
    spec = SemanticSpec(expected_steps=(SemanticStep("percent_of", "of"),))
    frozen = classify_outcome(
        spec=spec,
        plan=plan,
        execution=execution,
        semantics_ok=True,
        semantics_unit_ok=None,
        semantics_percentage_ok=None,
        plan_refused=False,
        plan_refusal_reason=None,
        expected_answer="6.48",
    )
    # The frozen flag stays False here (skeleton matched) — the defect.
    assert frozen.incorrect_but_arithmetically_verified is False
    # The corrected successor counts it.
    corrected = classify_outcome_corrected(
        spec=spec,
        plan=plan,
        execution=execution,
        binding_ok=True,
        plan_refusal_reason=None,
        expected_answer="6.48",
    )
    assert corrected.incorrect_but_arithmetically_verified is True
