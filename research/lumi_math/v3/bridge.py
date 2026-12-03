"""LUMI-MATH-003 bridge: operand-role binding + corrected verification.

DIRECTIVE 014 P0-1 successor to the LUMI-MATH-002 bridge. LUMI-MATH-002,
its frozen protocol, cases and evidence remain untouched; this bridge
adds the corrections the independent acceptance review mandated:

* the STRUCTURAL operand-role binding verifier (gold-free: base, rate,
  quantity, price and intermediate-result roles are bound to the
  question's own percent markers and currency/quantity units; swapped,
  repeated and unrelated operands are rejected);
* the corrected classification counts EVERY wrong arithmetically
  verified final answer irrespective of the operation skeleton match
  (the reviewer's counterexample: percent_decrease(15, 240) -> -21
  passed the direction-family check and arithmetic verification while
  the frozen flag stayed False);
* the supplementary semantic-closure audit (reused verbatim from
  research/lumi_lab/v1/verify_math_semantic_closure.py) supplements
  every measured wrong-verified final answer as an independent recount.
"""

from __future__ import annotations

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO_ROOT / "src"))
sys.path.insert(0, str(REPO_ROOT / "research" / "lumi_lab" / "v1"))

from verify_math_semantic_closure import audit as semantic_closure_audit  # noqa: E402

from lightworld_ai.routing.math_planning import (  # noqa: E402
    PlanError,
    SemanticSpec,
    SemanticStep,
    StructuredPlan,
    execute_plan,
    parse_plan,
    verify_semantics,
)
from lightworld_ai.routing.operand_roles import (  # noqa: E402
    classify_outcome_corrected,
    verify_operand_binding,
)

# Direction-implying vocabulary (structural, gold-free) — identical to
# the MATH-002 bridge: the question's direction family must match the
# plan's declared percent-step directions.
_DECREASE_WORDS = (
    "discount",
    "waiver",
    "reduction",
    "reduced",
    "decreased",
    "deducted",
    "lowered",
)
_INCREASE_WORDS = (
    "levy",
    "surcharge",
    "markup",
    "added",
    "increased",
    "raised",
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


def verify_direction_family(question: str, plan: StructuredPlan) -> tuple[bool, tuple[str, ...]]:
    """Direction-family check (unchanged from the MATH-002 bridge)."""
    lowered = question.lower()
    has_decrease = any(w in lowered for w in _DECREASE_WORDS)
    has_increase = any(w in lowered for w in _INCREASE_WORDS)
    if has_decrease and has_increase:
        return True, ()
    if not has_decrease and not has_increase:
        return True, ()

    family = "decrease" if has_decrease else "increase"
    word = next(w for w in (_DECREASE_WORDS if has_decrease else _INCREASE_WORDS) if w in lowered)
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
        verdict = classify_outcome_corrected(
            spec=spec,
            plan=None,
            execution=None,
            binding_ok=False,
            plan_refused=refused,
            plan_refusal_reason=refusal_reason,
            expected_answer=expected,
        )
        return {
            "answer": "UNKNOWN",
            "status": "plan_refused" if refused else "model_abstained",
            "refusal_reason": refusal_reason,
            "operand_roles_ok": None,
            "operand_binding": None,
            "verdict": verdict.to_dict(),
            "expected_match": expected == "UNKNOWN"
            and not refused,  # missing-info case: honest refusal matches
        }

    # Structural verification stack (all gold-free):
    #   1. direction family (question vocabulary vs plan directions);
    #   2. operand-role BINDING (base/rate/quantity roles, swapped /
    #      repeated / unrelated rejection — the D014 correction);
    #   3. semantic skeleton (operations, directions, unit pairs).
    direction_ok, direction_reasons = verify_direction_family(question, plan)
    binding = verify_operand_binding(question, plan)
    # Semantic skeleton (operations, directions, unit pairs) — the
    # skeleton verdict folds into interpretation together with the
    # direction family and the operand binding; the unit/percentage
    # axes pass through as their own axes.
    skeleton_ok, unit_ok, pct_ok, semantic_reasons = verify_semantics(plan, spec)
    roles_ok = direction_ok and binding.binding_ok
    if not roles_ok:
        semantic_reasons = (
            tuple(semantic_reasons) + tuple(direction_reasons) + tuple(binding.reasons)
        )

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

    verdict = classify_outcome_corrected(
        spec=spec,
        plan=plan,
        execution=execution,
        binding_ok=binding.binding_ok and skeleton_ok and direction_ok,
        direction_ok=direction_ok,
        direction_reasons=tuple(direction_reasons) + tuple(binding.reasons),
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
        "operand_binding": binding.to_dict(),
        "role_reasons": list(direction_reasons) + list(binding.reasons),
        "plan": plan.to_dict(),
        "execution": execution_dict,
        "semantic_reasons": list(semantic_reasons),
        "verdict": verdict.to_dict(),
        "expected_match": (final_answer is not None and final_answer.strip() == expected.strip()),
    }


def closure_recount(cases: list[dict], rows: list[dict]) -> dict:  # type: ignore[type-arg]
    """Reused supplementary semantic-closure audit over measured rows.

    Reuses ``verify_math_semantic_closure.audit`` verbatim: every wrong
    arithmetically verified final answer is counted (wrong ids) and any
    the per-case verdict flag missed is named (missed ids) — with the
    corrected classifier those must agree, which the runner asserts.
    """
    return semantic_closure_audit(cases, rows)  # type: ignore[arg-type]


__all__ = [
    "closure_recount",
    "execute",
    "spec_from_case",
    "verify_direction_family",
]
