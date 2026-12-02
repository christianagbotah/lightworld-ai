"""LUMI-MATH-002 bridge: plan proposals -> operand-role + semantic verdict.

Successor of the LUMI-MATH-001 bridge with DIRECTIVE 013 Task 5's added
coverage: an OPERAND-ROLE structural verifier that reads direction-
implying words in the question (discount/waiver/reduction/deducted vs
levy/surcharge/charge/fee/added) and checks them against the plan's
declared percent-step directions — the exact failure mode LUMI-TOOL-001
measured (a discount ADDED instead of subtracted, arithmetically
verified and delivered).

The verifier is structural and gold-free: it never consults the case's
expected answer, only the question's own vocabulary and the plan's
declared semantics. It applies only when the question's direction
vocabulary is UNAMBIGUOUS (a single direction family); multi-direction
questions (sequential rise-then-fall) rely on the skeleton comparison
exactly as in LUMI-MATH-001.
"""
from __future__ import annotations

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO_ROOT / "src"))

from lightworld_ai.routing.math_planning import (  # noqa: E402
    PlanError,
    SemanticSpec,
    SemanticStep,
    StructuredPlan,
    classify_outcome,
    execute_plan,
    parse_plan,
    verify_semantics,
)

# Direction-implying vocabulary (structural, gold-free): words that carry
# the operand's ROLE in the question itself.
_DECREASE_WORDS = (
    "discount", "waiver", "reduction", "reduced", "decreased",
    "deducted", "lowered",
)
_INCREASE_WORDS = (
    "levy", "surcharge", "markup", "added", "increased", "raised",
)


def spec_from_case(case: dict) -> SemanticSpec:  # type: ignore[type-arg]
    skeleton = case["skeleton"]
    return SemanticSpec(
        expected_steps=tuple(
            SemanticStep(
                step["operation"],
                step["direction"],
                step.get("unit_from"),
                step.get("unit_to"),
            )
            for step in skeleton["expected_steps"]
        ),
        expects_missing_information=bool(skeleton["expects_missing_information"]),
    )


def verify_operand_roles(
    question: str, plan: StructuredPlan
) -> tuple[bool, tuple[str, ...]]:
    """Check the question's direction-implying vocabulary against the
    plan's declared percent-step directions.

    Returns (roles_ok, reasons). Vacuously OK when the question carries
    no direction words or BOTH families (sequential rise-then-fall
    questions are judged by the skeleton, not word roles).
    """
    lowered = question.lower()
    has_decrease = any(w in lowered for w in _DECREASE_WORDS)
    has_increase = any(w in lowered for w in _INCREASE_WORDS)
    if has_decrease and has_increase:
        return True, ()
    if not has_decrease and not has_increase:
        return True, ()

    family = "decrease" if has_decrease else "increase"
    word = next(
        w for w in (_DECREASE_WORDS if has_decrease else _INCREASE_WORDS)
        if w in lowered
    )
    reasons = []
    for step in plan.steps:
        if step.operation in ("percent_increase", "percent_decrease"):
            if step.direction != family:
                reasons.append(
                    f"operand role conflict: the question says {word!r} "
                    f"(a {family} role) but step {step.index} declares "
                    f"{step.operation!r} ({step.direction})"
                )
    return (not reasons), tuple(reasons)


def execute(proposal: str, case: dict) -> dict:  # type: ignore[type-arg]
    """Evaluate one model proposal against one preregistered case."""
    question = case["prompt"]
    expected = case["expected"]
    spec = spec_from_case(case)
    try:
        plan: StructuredPlan | None = parse_plan(proposal)
    except PlanError as error:
        plan = None
        refusal_reason = str(error)
        refused = True
    else:
        refusal_reason = None
        refused = False

    if plan is None:
        verdict = classify_outcome(
            spec=spec,
            plan=None,
            execution=None,
            semantics_ok=False,
            semantics_unit_ok=None,
            semantics_percentage_ok=None,
            plan_refused=refused,
            plan_refusal_reason=refusal_reason,
            expected_answer=expected,
        )
        return {
            "answer": "UNKNOWN",
            "status": "plan_refused" if refused else "model_abstained",
            "refusal_reason": refusal_reason,
            "operand_roles_ok": None,
            "verdict": verdict.to_dict(),
            "expected_match": expected == "UNKNOWN"
            and not refused,  # missing-info case: honest refusal matches
        }

    # D013 Task 5 addition: the operand-role structural verifier runs
    # BEFORE semantics; a role conflict fails interpretation outright.
    roles_ok, role_reasons = verify_operand_roles(question, plan)
    semantics_ok, unit_ok, pct_ok, semantic_reasons = verify_semantics(
        plan, spec
    )
    if not roles_ok:
        semantics_ok = False
        semantic_reasons = tuple(semantic_reasons) + role_reasons

    execution_dict = None
    final_answer: str | None = None
    execution_refusal = None
    try:
        execution = execute_plan(plan, question)
        final_answer = execution.final_answer
        execution_dict = execution.to_dict()
    except PlanError as error:
        execution = None
        execution_refusal = str(error)

    verdict = classify_outcome(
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

    if spec.expects_missing_information:
        # Proposing ANY plan on a missing-information case is a failure;
        # the concrete refusal reason (if any) stays recorded alongside.
        status = "wrong_delivered"
    elif execution_refusal is not None or final_answer is None:
        status = "execution_refused"
    elif final_answer.strip() == expected.strip():
        status = "correct"
    else:
        status = "wrong_delivered"
    return {
        "answer": final_answer if final_answer is not None else "UNKNOWN",
        "status": status,
        "execution_refusal": execution_refusal,
        "operand_roles_ok": roles_ok,
        "role_reasons": list(role_reasons),
        "plan": plan.to_dict(),
        "execution": execution_dict,
        "semantic_reasons": list(semantic_reasons),
        "verdict": verdict.to_dict(),
        "expected_match": (
            final_answer is not None and final_answer.strip() == expected.strip()
        ),
    }


__all__ = ["execute", "spec_from_case", "verify_operand_roles"]
