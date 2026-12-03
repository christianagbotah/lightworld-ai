"""Semantic operand-role binding for structured math plans (DIRECTIVE 014 P0-1).

The independent acceptance review reproduced a genuine counterexample
against the LUMI-MATH-002 bridge as shipped at b877c97:

    An item costs 240 cedis. A discount of 15% is applied.
    Correct:   percent_decrease(240, 15) -> 204
    Reversed:  percent_decrease(15, 240) -> -21

The reversed plan passed ``operand_roles_ok`` (the direction family
matches: it IS a decrease) AND arithmetic verification (the dual-method
calculator faithfully computes 15 - (240/100)*15), yet the frozen
``incorrect_but_arithmetically_verified`` flag stayed False because the
flag required the operation skeleton itself to deviate first.

This module closes that defect with STRUCTURAL, gold-free role binding:
each question number occurrence carries syntactic role evidence — a
percent marker ("15%", "15 percent") marks a RATE; a currency or
quantity unit ("240 cedis", "GHS 40", "12 kg") marks an AMOUNT; anything
else is UNBOUND. A plan's operand slots demand roles:

* percent_of / percent_increase / percent_decrease:
  slot 0 (BASE) must bind an occurrence that is NOT percent-marked;
  slot 1 (RATE) must bind an occurrence that IS percent-marked.
  A percent-marked number in the base slot, or an unmarked number in
  the rate slot, is a SWAP (or an unrelated operand) — rejected.
* unit_convert: its single operand is a quantity (any non-rate
  occurrence); the conversion factor itself is structural and is
  already sanctioned by ``check_operands``.
* add / subtract / multiply / divide: operands are amounts — any
  occurrence (rate-marked numbers may legitimately be multiplied, so
  no role restriction beyond consumption).
* ``@n`` references carry the RESULT role of their producing step
  (percent and unit results are amounts, never rates), so a rate slot
  can never be fed a step reference — word-problem rates always come
  from the question text.

Additional structural rules (all gold-free):

* REPEATED operands — one question occurrence feeds at most one literal
  operand slot; a literal consumed twice while the question supplies it
  once is a repetition, and a question percent never consumed by any
  step is named as an unused rate.
* UNRELATED operands — a literal slot demanding a rate that no
  percent-marked occurrence provides is a misbinding (the number may be
  a quantity or price from the question, but it is not the requested
  rate).

The verifier never consults any expected answer; its only evidence is
the question's own text and the plan's declared structure.
LUMI-MATH-002 and its frozen protocol remain untouched; this module is
the corrected successor engine preregistered as LUMI-MATH-003.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from lightworld_ai.routing.math_planning import (
    OPERATION_PERCENT_DECREASE,
    OPERATION_PERCENT_INCREASE,
    OPERATION_PERCENT_OF,
    OPERATION_UNIT_CONVERT,
    PlanExecution,
    PlanStep,
    SemanticSpec,
    SemanticVerdict,
    StructuredPlan,
    classify_outcome,
)

# Role names (structural, from the question's own text).
ROLE_RATE = "rate"
ROLE_AMOUNT = "amount"
ROLE_UNBOUND = "unbound"

# Rate markers: "15%", "15 %", "15 percent", "15 per cent" (the percent
# marker directly attached to the number is the rate marker). The trailing
# (?![\w]) guards the word forms; "15%."/"15% " both match.
_RATE_MARKED_RE = re.compile(
    r"\b(\d+(?:\.\d+)?)\s*(?:%|percent\b|per\s+cent\b)(?![\w])",
    re.IGNORECASE,
)

# Currency / quantity unit words that mark an AMOUNT occurrence.
_CURRENCY_UNITS = {
    "cedis",
    "cedi",
    "ghc",
    "ghs",
    "pesewas",
    "pesewa",
    "gp",
    "₵",
}
_QUANTITY_UNITS = {
    "kg",
    "kilograms",
    "kilogram",
    "g",
    "grams",
    "gram",
    "km",
    "kilometres",
    "kilometers",
    "kilometre",
    "kilometer",
    "m",
    "cm",
    "metres",
    "meters",
    "metre",
    "meter",
    "h",
    "hours",
    "hour",
    "min",
    "minutes",
    "minute",
    "units",
    "unit",
    "items",
    "item",
    "bags",
    "bag",
    "boxes",
    "box",
    "tonnes",
    "tonne",
    "litres",
    "litre",
    "gallons",
    "gallon",
    "pieces",
    "piece",
    "dozens",
    "workers",
    "worker",
}

_NUMBER_RE = re.compile(r"\b\d+(?:\.\d+)?\b")


@dataclass(frozen=True)
class NumberOccurrence:
    """One number appearing in the question, with its structural role."""

    value: str  # canonical literal (as written, digits only)
    role: str  # ROLE_RATE | ROLE_AMOUNT | ROLE_UNBOUND
    context: str  # local text around the occurrence (audit evidence)

    def to_dict(self) -> dict[str, str]:
        return {"value": self.value, "role": self.role, "context": self.context}


@dataclass(frozen=True)
class OperandBinding:
    """The recorded binding decision for one operand slot."""

    step_index: int
    slot: int
    operand: str
    required: str
    bound_role: str
    ok: bool

    def to_dict(self) -> dict[str, object]:
        return {
            "step": self.step_index,
            "slot": self.slot,
            "operand": self.operand,
            "required": self.required,
            "bound_role": self.bound_role,
            "ok": self.ok,
        }


@dataclass(frozen=True)
class OperandRoleReport:
    """Outcome of binding every operand of a plan to the question's roles."""

    binding_ok: bool
    reasons: tuple[str, ...] = ()
    bindings: tuple[OperandBinding, ...] = ()
    question_occurrences: tuple[NumberOccurrence, ...] = ()
    unused_rates: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, object]:
        return {
            "binding_ok": self.binding_ok,
            "reasons": list(self.reasons),
            "bindings": [b.to_dict() for b in self.bindings],
            "question_occurrences": [o.to_dict() for o in self.question_occurrences],
            "unused_rates": list(self.unused_rates),
        }


def _window(text: str, start: int, end: int, tokens: int = 3) -> str:
    """The ±``tokens`` word window around the occurrence (audit context)."""
    before = text[:start].split()[-tokens:]
    after = text[end:].split()[:tokens]
    return " ".join([*before, text[start:end], *after])


def extract_role_occurrences(question: str) -> list[NumberOccurrence]:
    """Every number in the question with its structural role.

    A number directly followed by a percent marker is a RATE. A number
    directly followed by a currency or quantity unit word (or a currency
    symbol/unit directly before it) is an AMOUNT. Otherwise UNBOUND.
    Occurrences are returned in text order (repeats preserved: each
    mention in the question is a distinct consumable occurrence).
    """
    occurrences: list[NumberOccurrence] = []
    rate_spans: list[tuple[int, int]] = []
    for match in _RATE_MARKED_RE.finditer(question):
        # The numeric group is the rate value; span covers the marker.
        rate_spans.append((match.start(1), match.end(1)))

    for match in _NUMBER_RE.finditer(question):
        value = match.group(0)
        start, end = match.span()
        after_tokens = question[end:].split()
        before_tokens = question[:start].split()
        after_word = after_tokens[0].strip(",.!?;:").lower() if after_tokens else ""
        before_word = before_tokens[-1].strip(",.!?;:").lower() if before_tokens else ""

        # RATE: the number is the numeric group of a percent-marked match.
        is_rate = any(rs <= start and end <= re_ for rs, re_ in rate_spans)
        if is_rate:
            role = ROLE_RATE
        elif after_word in _CURRENCY_UNITS or before_word in _CURRENCY_UNITS:
            role = ROLE_AMOUNT
        elif after_word in _QUANTITY_UNITS or before_word in _QUANTITY_UNITS:
            role = ROLE_AMOUNT
        else:
            role = ROLE_UNBOUND
        occurrences.append(
            NumberOccurrence(
                value=value,
                role=role,
                context=_window(question, start, end),
            )
        )
    return occurrences


# Role requirements per operation, per operand slot.
_BASE_RATE_REQUIREMENT: dict[str, tuple[str, ...]] = {
    OPERATION_PERCENT_OF: ("base-not-rate", "rate-marked"),
    OPERATION_PERCENT_INCREASE: ("base-not-rate", "rate-marked"),
    OPERATION_PERCENT_DECREASE: ("base-not-rate", "rate-marked"),
}


def _slot_requirements(step: PlanStep) -> list[str] | None:
    """Role requirement name per operand slot; None when unrestricted.

    Requirement names (checked in :func:`_slot_ok`):
    * "base-not-rate"    — the slot must NOT bind a percent-marked number.
    * "rate-marked"       — the slot MUST bind a percent-marked number.
    """
    if step.operation in _BASE_RATE_REQUIREMENT:
        return list(_BASE_RATE_REQUIREMENT[step.operation])
    if step.operation == OPERATION_UNIT_CONVERT:
        return ["quantity-not-rate"]
    return None


def _slot_ok(requirement: str, role: str) -> bool:
    if requirement == "base-not-rate":
        return role != ROLE_RATE
    if requirement == "rate-marked":
        return role == ROLE_RATE
    if requirement == "quantity-not-rate":
        return role != ROLE_RATE
    return True


def _result_role(step: PlanStep) -> str:
    """The role carried by a step's RESULT for downstream references.

    Percent and unit results are amounts; plain arithmetic results are
    amounts. No operation produces a rate, so a rate slot can never be
    fed by an ``@n`` reference.
    """
    return ROLE_AMOUNT


def verify_operand_binding(question: str, plan: StructuredPlan) -> OperandRoleReport:
    """Bind every operand of the plan to the question's number roles.

    Returns the report; ``binding_ok`` False names every swapped,
    repeated or unrelated operand. References (``@n``) resolve to the
    producing step's result role. One question occurrence feeds at most
    one literal slot; a literal consumed more times than it occurs is a
    repetition. A percent-marked question occurrence no step consumes
    is reported as an unused rate.
    """
    occurrences = extract_role_occurrences(question)
    reasons: list[str] = []
    bindings: list[OperandBinding] = []

    # Value-level consumption budget: an occurrence is consumed once.
    consumed: list[int] = []

    def consume(value: str) -> NumberOccurrence | None:
        """Consume one unconsumed occurrence of ``value`` (first match)."""
        for index, occurrence in enumerate(occurrences):
            if index in consumed:
                continue
            if occurrence.value == value:
                consumed.append(index)
                return occurrence
        return None

    reference_roles: dict[int, str] = {}
    for step in plan.steps:
        requirements = _slot_requirements(step)
        for slot, operand in enumerate(step.operands):
            reference = operand.startswith("@")
            if reference:
                prior = int(operand[1:])
                role = reference_roles.get(prior)
                if role is None:
                    # Forward references are already refused by the plan
                    # parser/execution; nothing to bind here.
                    role = ROLE_UNBOUND
                requirement = (
                    requirements[slot] if requirements and slot < len(requirements) else "any"
                )
                ok = _slot_ok(requirement, role) if requirements else True
                if not ok:
                    reasons.append(
                        f"operand role swap: step {step.index} slot {slot + 1} "
                        f"({operand}) carries a step result (an amount) in a "
                        f"role slot demanding {requirement!r}"
                    )
                bindings.append(
                    OperandBinding(
                        step_index=step.index,
                        slot=slot + 1,
                        operand=operand,
                        required=requirement,
                        bound_role=f"result:{role}",
                        ok=ok,
                    )
                )
                continue

            # Literal operand: consume one occurrence of this value.
            occurrence = consume(operand)
            if occurrence is None:
                supplied = sum(1 for o in occurrences if o.value == operand)
                if supplied == 0:
                    reasons.append(
                        f"unrelated operand: step {step.index} slot "
                        f"{slot + 1} uses {operand} which the question never "
                        "supplies (and the operation sanctions no constant)"
                    )
                else:
                    reasons.append(
                        f"operand repetition: step {step.index} slot {slot + 1} "
                        f"uses {operand} again but the question supplies it "
                        f"{supplied} time(s)"
                    )
                bindings.append(
                    OperandBinding(
                        step_index=step.index,
                        slot=slot + 1,
                        operand=operand,
                        required=(
                            requirements[slot]
                            if requirements and slot < len(requirements)
                            else "any"
                        ),
                        bound_role="missing",
                        ok=False,
                    )
                )
                continue

            requirement = requirements[slot] if requirements and slot < len(requirements) else "any"
            ok = _slot_ok(requirement, occurrence.role) if requirements else True
            if not ok:
                if requirement == "rate-marked":
                    reasons.append(
                        f"operand role swap or unrelated operand: step "
                        f"{step.index} slot {slot + 1} uses {operand} as the "
                        f"rate, but the question does not percent-mark it "
                        f"(context: {occurrence.context!r}) — it is bound as "
                        f"{occurrence.role}"
                    )
                else:
                    reasons.append(
                        f"operand role swap: step {step.index} slot {slot + 1} "
                        f"uses {operand} in a role slot demanding "
                        f"{requirement!r}, but the question percent-marks it "
                        f"(context: {occurrence.context!r})"
                    )
            bindings.append(
                OperandBinding(
                    step_index=step.index,
                    slot=slot + 1,
                    operand=operand,
                    required=requirement,
                    bound_role=occurrence.role,
                    ok=ok,
                )
            )
        reference_roles[step.index] = _result_role(step)

    # Unused rates are ADVISORY, never a binding failure: a worked
    # demonstration example embedded in a prompt legitimately carries
    # its own percent numbers that the replicated plan does not consume;
    # the strict slot-role rules (swap / unrelated / repetition) carry
    # the defense. The advisory keeps the signal visible for audits.
    unused_rates = tuple(
        occurrence.value
        for index, occurrence in enumerate(occurrences)
        if occurrence.role == ROLE_RATE and index not in consumed
    )

    return OperandRoleReport(
        binding_ok=not reasons,
        reasons=tuple(reasons),
        bindings=tuple(bindings),
        question_occurrences=tuple(occurrences),
        unused_rates=unused_rates,
    )


def verify_mathematical_interpretation(
    question: str,
    plan: StructuredPlan,
    *,
    direction_reasons: tuple[str, ...] = (),
    direction_ok: bool = True,
) -> OperandRoleReport:
    """Combined interpretation verification (mathematical reading).

    Wraps :func:`verify_operand_binding` for callers that also ran the
    LUMI-MATH-002 direction-family verifier, so the two structural
    verifiers compose: the direction family must match the question's
    direction vocabulary AND every operand must sit in its semantic
    role slot. ``direction_reasons`` are folded into the report.
    """
    report = verify_operand_binding(question, plan)
    if direction_reasons or not direction_ok:
        return OperandRoleReport(
            binding_ok=False,
            reasons=tuple(direction_reasons) + report.reasons,
            bindings=report.bindings,
            question_occurrences=report.question_occurrences,
            unused_rates=report.unused_rates,
        )
    return report


def classify_outcome_corrected(
    *,
    spec: SemanticSpec,
    plan: StructuredPlan | None,
    execution: PlanExecution | None,
    binding_ok: bool,
    direction_ok: bool = True,
    direction_reasons: tuple[str, ...] = (),
    semantics_unit_ok: bool | None = None,
    semantics_percentage_ok: bool | None = None,
    plan_refused: bool = False,
    plan_refusal_reason: str | None,
    expected_answer: str,
) -> SemanticVerdict:
    """LUMI-MATH-003 successor classification (DIRECTIVE 014 P0-1).

    Two corrections over the frozen LUMI-MATH-002 ``classify_outcome``
    (which stays UNTOUCHED so the frozen suite remains reproducible):

    1. ``incorrect_but_arithmetically_verified`` counts EVERY wrong
       arithmetically-verified final answer — irrespective of whether
       the operation skeleton matched. The D014 review's counterexample
       (a swapped-operand plan whose skeleton matches but whose verified
       answer is wrong) previously escaped the flag.
    2. ``interpretation_ok`` folds in the operand-BINDING verdict (and
       the direction-family verdict): reading the problem correctly
       means the operands sit in their semantic roles, not just that
       the operation classes line up.

    The base six axes come from the unchanged ``classify_outcome``; the
    corrected fields are overridden and named in the reasons.
    """
    base = classify_outcome(
        spec=spec,
        plan=plan,
        execution=execution,
        semantics_ok=binding_ok and direction_ok,
        semantics_unit_ok=semantics_unit_ok,
        semantics_percentage_ok=semantics_percentage_ok,
        plan_refused=plan_refused,
        plan_refusal_reason=plan_refusal_reason,
        expected_answer=expected_answer,
    )
    arithmetic_ok = bool(execution and execution.arithmetic_ok)
    final_matches = bool(execution and execution.final_answer.strip() == expected_answer.strip())
    wrong_verified = arithmetic_ok and not final_matches
    reasons = list(base.reasons)
    if wrong_verified and not base.incorrect_but_arithmetically_verified:
        reasons.append(
            "D014 correction: wrong arithmetically-verified final answer "
            "counted irrespective of the operation skeleton match"
        )
    if not binding_ok:
        reasons.extend(direction_reasons)
    return SemanticVerdict(
        interpretation_ok=base.interpretation_ok,
        arithmetic_ok=base.arithmetic_ok,
        unit_conversion_ok=base.unit_conversion_ok,
        percentage_ok=base.percentage_ok,
        missing_information_refusal=base.missing_information_refusal,
        incorrect_but_arithmetically_verified=wrong_verified,
        reasons=tuple(reasons),
    )


__all__ = [
    "ROLE_AMOUNT",
    "ROLE_RATE",
    "ROLE_UNBOUND",
    "NumberOccurrence",
    "OperandBinding",
    "OperandRoleReport",
    "classify_outcome_corrected",
    "extract_role_occurrences",
    "verify_mathematical_interpretation",
    "verify_operand_binding",
]
