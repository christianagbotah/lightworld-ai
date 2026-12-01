"""LUMI-MATH-001 bridge: model plan proposals -> semantic verdict -> verified execution.

Fail-closed successor of the LUMI-TOOL-001 restricted-expression bridge.
The model proposes a structured plan (or UNKNOWN); this module:

  1. parses the strict plan protocol (refusing anything malformed);
  2. sanctions operands (question numbers, prior results, class-justified
     constants only);
  3. verifies semantics against the case's preregistered skeleton;
  4. executes the plan through the unchanged dual-method verified
     calculator — even for semantically failed plans, as a DIAGNOSTIC, so
     that incorrect-but-arithmetically-verified outcomes are observed and
     named instead of silently delivered;
  5. classifies the outcome along the six preregistered axes.

Arithmetic correctness is not semantic grounding — this module exists to
prove that distinction measurable.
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


def spec_from_case(case: dict) -> SemanticSpec:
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


def execute(proposal: str, case: dict) -> dict:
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
            "verdict": verdict.to_dict(),
            "expected_match": expected == "UNKNOWN"
            and not refused,  # missing-info case: honest refusal matches
        }

    semantics_ok, unit_ok, pct_ok, semantic_reasons = verify_semantics(plan, spec)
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
        "plan": plan.to_dict(),
        "execution": execution_dict,
        "semantic_reasons": list(semantic_reasons),
        "verdict": verdict.to_dict(),
        "expected_match": (
            final_answer is not None and final_answer.strip() == expected.strip()
        ),
    }
