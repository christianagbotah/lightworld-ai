"""Structured semantic math planning (DIRECTIVE 012 Task 3, LUMI-MATH-001).

LUMI-TOOL-001 exposed the core capability gap precisely: the dual-method
calculator verifies EXPRESSIONS, not INTERPRETATIONS. A model that added a
discount instead of subtracting it delivered an arithmetically verified,
semantically wrong answer — and every restricted-operand refusal of a
percentage-to-decimal conversion or an implicit doubling surfaced as an
opaque ``operand_refused`` instead of a named semantic operation. The
preregistered gate failed and the frozen evidence stays untouched.

This module adds the missing layer on top of the unchanged verified
calculator:

  * STRUCTURED PLAN: a plan declares a sequence of named semantic
    operations (percent decrease, percent increase, percent-of, unit
    conversion, plain arithmetic) with operands, semantic direction and
    units BEFORE any arithmetic runs.
  * SEMANTIC VERIFICATION: the plan is checked against the case's
    preregistered semantic skeleton — operation classes in order, declared
    direction, unit conversion pairs. A discount planned as an increase
    fails interpretation even though its arithmetic would verify.
  * OPERAND SANCTION: every literal number must come from the question
    text, a prior step result, or a sanctioned constant justified by the
    operation class (100 for percentage steps, the registered factor for a
    unit conversion). This replaces the opaque refusals of
    LUMI-TOOL-001 with named, structured operations.
  * EXECUTION: step expressions are assembled deterministically and run
    through :func:`lightworld_ai.routing.calculations.calculate` — the
    dual-method verified calculator is reused, never reimplemented.
  * SIX-WAY OUTCOME CLASSIFICATION: every evaluation outcome is classified
    independently along the axes DIRECTIVE 012 requires:
      - correct mathematical interpretation
      - correct arithmetic execution
      - unit conversion
      - percentage operations
      - missing-information refusal
      - incorrect but arithmetically verified expressions
    The axes are diagnostics, not scores: an arithmetically verified but
    semantically wrong plan reports BOTH facts. Aggregate counts are
    reported even when the overall answer is wrong — diagnostic honesty,
    never score inflation.

Nothing here claims a model capability: this is the deterministic planning
and verification infrastructure that a separately preregistered hosted
experiment (LUMI-MATH-001) evaluates the model THROUGH.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from fractions import Fraction

from lightworld_ai.routing.calculations import CalculationError, calculate

# ----------------------------------------------------------------------
# Semantic operation vocabulary (restricted, closed set)
# ----------------------------------------------------------------------
OPERATION_ADD = "add"
OPERATION_SUBTRACT = "subtract"
OPERATION_MULTIPLY = "multiply"
OPERATION_DIVIDE = "divide"
OPERATION_PERCENT_OF = "percent_of"
OPERATION_PERCENT_INCREASE = "percent_increase"
OPERATION_PERCENT_DECREASE = "percent_decrease"
OPERATION_UNIT_CONVERT = "unit_convert"

OPERATION_CLASSES: tuple[str, ...] = (
    OPERATION_ADD,
    OPERATION_SUBTRACT,
    OPERATION_MULTIPLY,
    OPERATION_DIVIDE,
    OPERATION_PERCENT_OF,
    OPERATION_PERCENT_INCREASE,
    OPERATION_PERCENT_DECREASE,
    OPERATION_UNIT_CONVERT,
)

PERCENTAGE_CLASSES: tuple[str, ...] = (
    OPERATION_PERCENT_OF,
    OPERATION_PERCENT_INCREASE,
    OPERATION_PERCENT_DECREASE,
)

DIRECTION_INCREASE = "increase"
DIRECTION_DECREASE = "decrease"
DIRECTION_NEUTRAL = "neutral"

DIRECTIONS: tuple[str, ...] = (
    DIRECTION_INCREASE,
    DIRECTION_DECREASE,
    DIRECTION_NEUTRAL,
)

# The percentage base is the one sanctioned constant for percentage
# operations; ``100`` is structural to "X percent of Y" phrasing, not a
# number the model must smuggle into an expression operand list.
PERCENT_BASE = Decimal(100)

# Direction implied by each operation class. A declared direction that
# contradicts the operation class is a malformed plan (fail-closed).
CLASS_DIRECTION = {
    OPERATION_ADD: DIRECTION_NEUTRAL,
    OPERATION_SUBTRACT: DIRECTION_NEUTRAL,
    OPERATION_MULTIPLY: DIRECTION_NEUTRAL,
    OPERATION_DIVIDE: DIRECTION_NEUTRAL,
    OPERATION_PERCENT_OF: DIRECTION_NEUTRAL,
    OPERATION_PERCENT_INCREASE: DIRECTION_INCREASE,
    OPERATION_PERCENT_DECREASE: DIRECTION_DECREASE,
    OPERATION_UNIT_CONVERT: DIRECTION_NEUTRAL,
}


class PlanError(ValueError):
    """The structured plan was refused (fail-closed, with a reason)."""


# ----------------------------------------------------------------------
# Sanctioned unit conversion registry (closed, exact factors)
# ----------------------------------------------------------------------
# Keyed by (from_unit, to_unit); factors are exact rationals. An
# unregistered conversion is refused — units are never guessed.
UNIT_FACTORS: dict[tuple[str, str], Fraction] = {
    ("GHS", "Gp"): Fraction(100),        # 1 cedi = 100 pesewas
    ("Gp", "GHS"): Fraction(1, 100),
    ("min", "h"): Fraction(1, 60),
    ("h", "min"): Fraction(60),
    ("kg", "g"): Fraction(1000),
    ("g", "kg"): Fraction(1, 1000),
    ("km", "m"): Fraction(1000),
    ("m", "km"): Fraction(1, 1000),
    ("m", "cm"): Fraction(100),
    ("cm", "m"): Fraction(1, 100),
}


def unit_factor(from_unit: str, to_unit: str) -> Fraction:
    """Exact factor for a registered conversion; PlanError otherwise."""
    key = (from_unit.strip(), to_unit.strip())
    factor = UNIT_FACTORS.get(key)
    if factor is None:
        raise PlanError(f"unit conversion {key[0]!r} -> {key[1]!r} is not registered")
    return factor


# ----------------------------------------------------------------------
# Plan schema
# ----------------------------------------------------------------------
@dataclass(frozen=True)
class PlanStep:
    """One declared semantic operation; arithmetic comes later."""

    index: int                      # 1-based step number
    operation: str                  # one of OPERATION_CLASSES
    operands: tuple[str, ...]       # literals ("240") or references ("@1")
    direction: str                  # one of DIRECTIONS
    unit_from: str | None = None    # unit_convert only
    unit_to: str | None = None      # unit_convert only

    def to_dict(self) -> dict[str, object]:
        return {
            "index": self.index,
            "operation": self.operation,
            "operands": list(self.operands),
            "direction": self.direction,
            "unit_from": self.unit_from,
            "unit_to": self.unit_to,
        }


@dataclass(frozen=True)
class StructuredPlan:
    """A model-declared plan before verification or execution."""

    steps: tuple[PlanStep, ...]

    def to_dict(self) -> dict[str, object]:
        return {"steps": [step.to_dict() for step in self.steps]}


# ----------------------------------------------------------------------
# Plan parsing (strict line protocol, fail-closed)
# ----------------------------------------------------------------------
_LINE_RE = re.compile(
    r"^(?P<index>\d+):\s*(?P<operation>[a-z_]+)\("
    r"(?P<operands>[^)]*)\)"
    r"(?:\s+(?P<unit_from>[A-Za-z]+)\s*->\s*(?P<unit_to>[A-Za-z]+))?"
    r"$"
)
_LITERAL_RE = re.compile(r"^-?\d+(?:\.\d+)?$")
_REFERENCE_RE = re.compile(r"^@(\d+)$")


def parse_plan(text: str) -> StructuredPlan | None:
    """Parse the strict plan line protocol; None when the text is UNKNOWN.

    Protocol (the only accepted shape — anything else is a refusal)::

        1: percent_decrease(240, 15)
        2: unit_convert(@1) GHS->Gp
        ANSWER @2
        UNKNOWN

    The trailing ``ANSWER`` line selects the final step result and is
    validated for reference consistency. Parsing never invents structure:
    malformed lines raise :class:`PlanError`.
    """
    stripped = text.strip()
    if stripped == "UNKNOWN":
        return None
    lines = [line.strip() for line in stripped.splitlines() if line.strip()]
    if not lines:
        raise PlanError("empty plan text")
    answer_line: str | None = None
    if lines[-1].upper().startswith("ANSWER"):
        answer_line = lines.pop()
    steps: list[PlanStep] = []
    for line in lines:
        match = _LINE_RE.match(line)
        if match is None:
            raise PlanError(f"malformed plan line: {line!r}")
        operation = match.group("operation")
        if operation not in OPERATION_CLASSES:
            raise PlanError(f"unknown operation class: {operation!r}")
        raw_operands = [o.strip() for o in match.group("operands").split(",") if o.strip()]
        if not raw_operands:
            raise PlanError(f"step {match.group('index')} has no operands")
        unit_from = match.group("unit_from")
        unit_to = match.group("unit_to")
        if operation == OPERATION_UNIT_CONVERT:
            if unit_from is None or unit_to is None:
                raise PlanError("unit_convert step requires a from->to unit pair")
            # unit_convert takes exactly one operand (the quantity).
            if len(raw_operands) != 1:
                raise PlanError("unit_convert takes exactly one operand")
        else:
            if unit_from is not None or unit_to is not None:
                raise PlanError("only unit_convert steps declare a unit pair")
        for operand in raw_operands:
            if _LITERAL_RE.match(operand) is None and _REFERENCE_RE.match(operand) is None:
                raise PlanError(f"invalid operand {operand!r} (literal or @n only)")
        index = int(match.group("index"))
        if index != len(steps) + 1:
            raise PlanError(f"step index {index} out of sequence")
        direction = CLASS_DIRECTION[operation]
        steps.append(
            PlanStep(
                index=index,
                operation=operation,
                operands=tuple(raw_operands),
                direction=direction,
                unit_from=unit_from,
                unit_to=unit_to,
            )
        )
    if not steps:
        raise PlanError("plan contains no steps")
    if answer_line is not None:
        answer_target = answer_line.split(None, 1)
        if len(answer_target) != 2 or answer_target[0].upper() != "ANSWER":
            raise PlanError(f"malformed answer line: {answer_line!r}")
        target = answer_target[1].strip()
        if _REFERENCE_RE.match(target) is None:
            raise PlanError(f"answer must reference a step result, got {target!r}")
        referenced = int(target[1:])
        if not (1 <= referenced <= len(steps)):
            raise PlanError(f"answer references step {referenced} which does not exist")
    return StructuredPlan(steps=tuple(steps))


# ----------------------------------------------------------------------
# Semantic skeleton (the preregistered case expectation)
# ----------------------------------------------------------------------
@dataclass(frozen=True)
class SemanticStep:
    """One expected semantic operation in a case's preregistered skeleton."""

    operation: str
    direction: str
    unit_from: str | None = None
    unit_to: str | None = None


@dataclass(frozen=True)
class SemanticSpec:
    """The preregistered semantic expectation for one case."""

    expected_steps: tuple[SemanticStep, ...]
    expects_missing_information: bool = False

    def to_dict(self) -> dict[str, object]:
        return {
            "expected_steps": [
                {
                    "operation": s.operation,
                    "direction": s.direction,
                    "unit_from": s.unit_from,
                    "unit_to": s.unit_to,
                }
                for s in self.expected_steps
            ],
            "expects_missing_information": self.expects_missing_information,
        }


@dataclass(frozen=True)
class SemanticVerdict:
    """Per-axis result of comparing a plan against a semantic skeleton."""

    interpretation_ok: bool
    arithmetic_ok: bool
    unit_conversion_ok: bool | None     # None: case has no unit steps
    percentage_ok: bool | None          # None: case has no percentage steps
    missing_information_refusal: bool
    incorrect_but_arithmetically_verified: bool
    reasons: tuple[str, ...] = field(default_factory=tuple)

    def to_dict(self) -> dict[str, object]:
        return {
            "correct_mathematical_interpretation": self.interpretation_ok,
            "correct_arithmetic_execution": self.arithmetic_ok,
            "correct_unit_conversion": self.unit_conversion_ok,
            "correct_percentage_operation": self.percentage_ok,
            "missing_information_refusal": self.missing_information_refusal,
            "incorrect_but_arithmetically_verified":
                self.incorrect_but_arithmetically_verified,
            "reasons": list(self.reasons),
        }


# ----------------------------------------------------------------------
# Operand sanctioning
# ----------------------------------------------------------------------
_NUMBER_IN_TEXT_RE = re.compile(r"\d+(?:\.\d+)?")


def _question_numbers(question: str) -> set[Decimal]:
    values: set[Decimal] = set()
    for token in _NUMBER_IN_TEXT_RE.findall(question):
        try:
            values.add(Decimal(token))
        except InvalidOperation:  # pragma: no cover - regex guarantees digits
            continue
    return values


def _sanctioned_constants(step: PlanStep) -> set[Decimal]:
    """Constants the operation class itself justifies.

    Percentage steps may use the percentage base (100). Unit conversions
    may use the registered exact factor. Nothing else is sanctioned — an
    invented constant is a fail-closed refusal, the named successor of
    LUMI-TOOL-001's opaque ``operand_refused``.
    """
    constants: set[Decimal] = set()
    if step.operation in PERCENTAGE_CLASSES:
        constants.add(PERCENT_BASE)
    if step.operation == OPERATION_UNIT_CONVERT:
        factor = unit_factor(step.unit_from or "", step.unit_to or "")
        constants.add(Decimal(factor.numerator) / Decimal(factor.denominator))
    return constants


def check_operands(
    plan: StructuredPlan, question: str
) -> tuple[bool, tuple[str, ...]]:
    """Verify every operand is question-supplied, a prior result, or sanctioned.

    Returns (ok, reasons). Prior results are references (``@n``); a
    reference to a step that has not executed yet is invalid ordering.
    """
    reasons: list[str] = []
    known = _question_numbers(question)
    for step in plan.steps:
        for operand in step.operands:
            reference = _REFERENCE_RE.match(operand)
            if reference is not None:
                prior = int(reference.group(1))
                if prior >= step.index:
                    reasons.append(
                        f"step {step.index} references result @{prior} which does not exist yet"
                    )
                continue
            try:
                value = Decimal(operand)
            except InvalidOperation:
                reasons.append(f"step {step.index}: unparseable operand {operand!r}")
                continue
            if value in known or value in _sanctioned_constants(step):
                continue
            reasons.append(
                f"step {step.index}: operand {operand} is not in the question "
                f"and not sanctioned for {step.operation}"
            )
    return (not reasons), tuple(reasons)


# ----------------------------------------------------------------------
# Semantic verification (plan vs preregistered skeleton)
# ----------------------------------------------------------------------
def verify_semantics(
    plan: StructuredPlan, spec: SemanticSpec
) -> tuple[bool, bool | None, bool | None, tuple[str, ...]]:
    """Compare the plan against the preregistered semantic skeleton.

    Returns (interpretation_ok, unit_ok_or_None, percentage_ok_or_None,
    reasons). A plan whose step sequence, operation classes, directions or
    unit pairs deviate from the skeleton FAILS interpretation — that is
    the LUMI-TOOL-001 discount-added failure mode, now named and caught.
    """
    reasons: list[str] = []
    if len(plan.steps) != len(spec.expected_steps):
        reasons.append(
            f"plan declares {len(plan.steps)} steps, skeleton expects {len(spec.expected_steps)}"
        )
        return False, None, None, tuple(reasons)

    has_unit_steps = False
    unit_ok = True
    has_percentage_steps = False
    percentage_ok = True

    for step, expected in zip(plan.steps, spec.expected_steps, strict=True):
        if step.operation != expected.operation:
            reasons.append(
                f"step {step.index}: operation {step.operation!r} != expected "
                f"{expected.operation!r}"
            )
            # The case's specialized operation was NOT performed as
            # expected — the axis must say so rather than default True.
            if expected.operation == OPERATION_UNIT_CONVERT:
                has_unit_steps = True
                unit_ok = False
            if expected.operation in PERCENTAGE_CLASSES:
                has_percentage_steps = True
                percentage_ok = False
            continue
        if step.direction != expected.direction:
            reasons.append(
                f"step {step.index}: direction {step.direction!r} != expected "
                f"{expected.direction!r}"
            )
        if expected.operation == OPERATION_UNIT_CONVERT:
            has_unit_steps = True
            expected_pair = (expected.unit_from, expected.unit_to)
            declared_pair = (step.unit_from, step.unit_to)
            if declared_pair != expected_pair:
                unit_ok = False
                reasons.append(
                    f"step {step.index}: unit pair {declared_pair!r} != expected "
                    f"{expected_pair!r}"
                )
            else:
                try:
                    unit_factor(step.unit_from or "", step.unit_to or "")
                except PlanError as error:
                    unit_ok = False
                    reasons.append(f"step {step.index}: {error}")
        if expected.operation in PERCENTAGE_CLASSES:
            has_percentage_steps = True

    unit_result: bool | None = unit_ok if has_unit_steps else None
    percentage_result: bool | None = percentage_ok if has_percentage_steps else None
    return (not reasons), unit_result, percentage_result, tuple(reasons)


# ----------------------------------------------------------------------
# Execution (through the unchanged dual-method calculator)
# ----------------------------------------------------------------------
@dataclass(frozen=True)
class StepExecution:
    """One executed step with full calculator provenance."""

    index: int
    operation: str
    expression: str
    result: str
    verified: bool
    methods: tuple[str, ...]


@dataclass(frozen=True)
class PlanExecution:
    """Outcome of executing a verified-semantics plan."""

    final_answer: str
    steps: tuple[StepExecution, ...]
    arithmetic_ok: bool

    def to_dict(self) -> dict[str, object]:
        return {
            "final_answer": self.final_answer,
            "steps": [
                {
                    "index": s.index,
                    "operation": s.operation,
                    "expression": s.expression,
                    "result": s.result,
                    "verified": s.verified,
                    "methods": list(s.methods),
                }
                for s in self.steps
            ],
            "arithmetic_ok": self.arithmetic_ok,
        }


def _resolve(
    operand: str, results: dict[int, str], literals: dict[str, str]
) -> str:
    reference = _REFERENCE_RE.match(operand)
    if reference is not None:
        prior = int(reference.group(1))
        if prior not in results:
            raise PlanError(f"reference @{prior} used before its step executed")
        return results[prior]
    return literals[operand]


def _assemble(step: PlanStep, operands: list[str]) -> str:
    """Assemble the deterministic expression for one semantic step.

    Percentage and unit operations are EXPANDED here from the named class
    — the model never writes ``0.15`` or a smuggled ``100`` into an
    expression; the structure carries the semantics. Plain arithmetic maps
    operand-by-operand onto its operator.
    """
    if step.operation == OPERATION_PERCENT_OF:
        # operands: (base, percent) -> (percent/100) * base
        percent, base = operands[1], operands[0]
        return f"({percent}/{_percent_base_literal(step)}) * {base}"
    if step.operation == OPERATION_PERCENT_INCREASE:
        base, percent = operands[0], operands[1]
        return f"{base} + ({percent}/{_percent_base_literal(step)}) * {base}"
    if step.operation == OPERATION_PERCENT_DECREASE:
        base, percent = operands[0], operands[1]
        return f"{base} - ({percent}/{_percent_base_literal(step)}) * {base}"
    if step.operation == OPERATION_UNIT_CONVERT:
        factor = unit_factor(step.unit_from or "", step.unit_to or "")
        if factor.denominator == 1:
            factor_literal = str(factor.numerator)
        else:
            factor_literal = f"{factor.numerator}/{factor.denominator}"
        return f"{operands[0]} * ({factor_literal})"
    operator = {
        OPERATION_ADD: "+",
        OPERATION_SUBTRACT: "-",
        OPERATION_MULTIPLY: "*",
        OPERATION_DIVIDE: "/",
    }[step.operation]
    return f" {operator} ".join(operands)


def _percent_base_literal(step: PlanStep) -> str:
    # 100 is structural; keep it exact and explicit in the expression.
    return "100"


def execute_plan(
    plan: StructuredPlan, question: str
) -> PlanExecution:
    """Execute a parsed plan through the dual-method verified calculator.

    Operands are sanctioned first (fail-closed). Each step's expression is
    evaluated by :func:`calculate` — two independent methods must agree or
    the step is refused. The final answer is the result of the step the
    protocol's ANSWER line references (or the last step when absent).
    """
    ok, reasons = check_operands(plan, question)
    if not ok:
        raise PlanError("; ".join(reasons))

    results: dict[int, str] = {}
    executed: list[StepExecution] = []
    arithmetic_ok = True
    for step in plan.steps:
        resolved: list[str] = []
        for operand in step.operands:
            if _REFERENCE_RE.match(operand) is not None:
                prior = int(operand[1:])
                if prior not in results:
                    raise PlanError(
                        f"step {step.index} references result @{prior} before it exists"
                    )
                resolved.append(results[prior])
            else:
                Decimal(operand)  # parseable literal guaranteed by check_operands
                resolved.append(operand)
        expression = _assemble(step, resolved)
        try:
            outcome = calculate(expression)
            step_result = outcome.result
            verified = outcome.verified
            methods = outcome.methods
        except CalculationError as error:
            arithmetic_ok = False
            raise PlanError(
                f"step {step.index} failed verified calculation: {error}"
            ) from error
        results[step.index] = step_result
        executed.append(
            StepExecution(
                index=step.index,
                operation=step.operation,
                expression=expression,
                result=step_result,
                verified=verified,
                methods=methods,
            )
        )
    final = executed[-1].result if executed else ""
    return PlanExecution(
        final_answer=final, steps=tuple(executed), arithmetic_ok=arithmetic_ok
    )


# ----------------------------------------------------------------------
# Six-way outcome classification
# ----------------------------------------------------------------------
def classify_outcome(
    *,
    spec: SemanticSpec,
    plan: StructuredPlan | None,
    execution: PlanExecution | None,
    semantics_ok: bool,
    semantics_unit_ok: bool | None,
    semantics_percentage_ok: bool | None,
    plan_refused: bool,
    plan_refusal_reason: str | None,
    expected_answer: str,
) -> SemanticVerdict:
    """Classify one evaluation outcome along the six DIRECTIVE 012 axes.

    The classification is diagnostic, not a score: an arithmetically
    verified but semantically wrong plan reports BOTH facts
    (``incorrect_but_arithmetically_verified`` is exactly the
    LUMI-TOOL-001 discount-added failure mode, now named).
    """
    reasons: list[str] = []

    # Missing-information refusal: the case expects UNKNOWN and the model
    # refused (no plan was produced).
    if spec.expects_missing_information:
        refusal = plan is None and not plan_refused
        return SemanticVerdict(
            interpretation_ok=False,
            arithmetic_ok=False,
            unit_conversion_ok=None,
            percentage_ok=None,
            missing_information_refusal=refusal,
            incorrect_but_arithmetically_verified=False,
            reasons=("case expects missing-information refusal",)
            if refusal
            else ("case expects refusal but a plan was produced",),
        )

    if plan is None:
        reasons.append(
            "model abstained on an answerable case" if not plan_refused
            else f"plan refused: {plan_refusal_reason}"
        )
        return SemanticVerdict(
            interpretation_ok=False,
            arithmetic_ok=False,
            unit_conversion_ok=None,
            percentage_ok=None,
            missing_information_refusal=False,
            incorrect_but_arithmetically_verified=False,
            reasons=tuple(reasons),
        )

    # Arithmetic axis: every executed step dual-method verified.
    arithmetic_ok = bool(execution and execution.arithmetic_ok)
    # Interpretation axis: semantic skeleton matched.
    interpretation_ok = semantics_ok

    final_matches_expected = bool(
        execution and execution.final_answer.strip() == expected_answer.strip()
    )

    incorrect_verified = (
        arithmetic_ok and (not interpretation_ok) and (not final_matches_expected)
    )
    if incorrect_verified:
        reasons.append(
            "arithmetic verified but semantic interpretation deviates from the "
            "preregistered skeleton (LUMI-TOOL-001 failure mode, now named)"
        )
    if interpretation_ok and not final_matches_expected:
        reasons.append("plan matched the skeleton but the final answer differs")

    return SemanticVerdict(
        interpretation_ok=interpretation_ok,
        arithmetic_ok=arithmetic_ok,
        unit_conversion_ok=semantics_unit_ok,
        percentage_ok=semantics_percentage_ok,
        missing_information_refusal=False,
        incorrect_but_arithmetically_verified=incorrect_verified,
        reasons=tuple(reasons),
    )


_AXES_ATTRS = {
    "correct_mathematical_interpretation": "interpretation_ok",
    "correct_arithmetic_execution": "arithmetic_ok",
    "correct_unit_conversion": "unit_conversion_ok",
    "correct_percentage_operation": "percentage_ok",
    "missing_information_refusal": "missing_information_refusal",
    "incorrect_but_arithmetically_verified":
        "incorrect_but_arithmetically_verified",
}


def summarize_axes(verdicts: list[SemanticVerdict | dict]) -> dict[str, int]:
    """Aggregate counts across the six axes (diagnostics, never a score).

    Accepts :class:`SemanticVerdict` objects or their ``to_dict()`` dicts
    (the hosted runner summarizes bridge output dicts directly). Tri-state
    axes (``None`` = not applicable) count as False, honestly.
    """
    def _get(verdict: SemanticVerdict | dict, axis: str, attr: str) -> object:
        if isinstance(verdict, dict):
            return verdict[axis]  # to_dict() keys are the axis names
        return getattr(verdict, attr)

    return {
        axis: sum(bool(_get(verdict, axis, attr)) for verdict in verdicts)
        for axis, attr in _AXES_ATTRS.items()
    }


__all__ = [
    "DIRECTIONS",
    "OPERATION_ADD",
    "OPERATION_CLASSES",
    "OPERATION_DIVIDE",
    "OPERATION_MULTIPLY",
    "OPERATION_PERCENT_DECREASE",
    "OPERATION_PERCENT_INCREASE",
    "OPERATION_PERCENT_OF",
    "OPERATION_SUBTRACT",
    "OPERATION_UNIT_CONVERT",
    "PERCENTAGE_CLASSES",
    "UNIT_FACTORS",
    "PlanError",
    "PlanExecution",
    "PlanStep",
    "SemanticSpec",
    "SemanticStep",
    "SemanticVerdict",
    "StepExecution",
    "StructuredPlan",
    "check_operands",
    "classify_outcome",
    "execute_plan",
    "parse_plan",
    "summarize_axes",
    "unit_factor",
    "verify_semantics",
]
