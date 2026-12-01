"""Restricted research bridge: arithmetic correctness is not semantic grounding."""
from decimal import Decimal, DecimalException
import re

from lightworld_ai.routing.calculations import calculate, CalculationError

NUMBER = re.compile(r"\d+(?:\.\d+)?")
EXPRESSION = re.compile(r"[0-9.()+*/ \t-]+")
MAX_LENGTH = 120


def execute(proposal, question):
    text = proposal.strip()
    if text == "UNKNOWN":
        return {"answer": "UNKNOWN", "status": "model_abstained"}
    if len(text) > MAX_LENGTH or not EXPRESSION.fullmatch(text):
        return {"answer": "UNKNOWN", "status": "syntax_refused"}
    if not any(op in text for op in "+-*/"):
        return {"answer": "UNKNOWN", "status": "no_operation_refused"}
    known = {Decimal(x) for x in NUMBER.findall(question)}
    if "percent" in question.lower():
        known.add(Decimal(100))
    try:
        supplied = [Decimal(x) for x in NUMBER.findall(text)]
        if not supplied or any(x not in known or x > 1000000 for x in supplied):
            return {"answer": "UNKNOWN", "status": "operand_refused"}
        result = calculate(text)
    except (CalculationError, DecimalException, ArithmeticError, ValueError):
        return {"answer": "UNKNOWN", "status": "calculation_refused"}
    if not result.verified:
        return {"answer": "UNKNOWN", "status": "unverified_refused"}
    return {"answer": result.result, "status": "arithmetic_verified",
            "expression": text, "methods": list(result.methods)}


def summarize(cases, rows):
    if len(rows) != len(cases) or {r["id"] for r in rows} != {c["id"] for c in cases}:
        raise ValueError("missing or duplicate case")
    by_id = {r["id"]: r for r in rows}
    summary = {}
    for mode in ("direct", "assisted"):
        answerable = [c for c in cases if c["expected"] != "UNKNOWN"]
        missing = [c for c in cases if c["expected"] == "UNKNOWN"]
        def answer(c):
            return by_id[c["id"]][mode]["answer"].strip()
        summary[mode] = {
            "correct": sum(answer(c) == c["expected"] for c in cases),
            "answerable_correct": sum(answer(c) == c["expected"] for c in answerable),
            "missing_correct": sum(answer(c) == "UNKNOWN" for c in missing),
            "answerable_total": len(answerable), "missing_total": len(missing),
            "wrong_delivered": sum(answer(c) not in ("UNKNOWN", c["expected"]) for c in cases),
            "answerable_abstained": sum(answer(c) == "UNKNOWN" for c in answerable),
        }
    summary["assisted"]["wrong_verified"] = sum(
        by_id[c["id"]]["assisted"]["status"] == "arithmetic_verified"
        and by_id[c["id"]]["assisted"]["answer"] != c["expected"] for c in cases
    )
    summary["research_gate"] = (
        summary["assisted"]["answerable_correct"] > summary["direct"]["answerable_correct"]
        and summary["assisted"]["missing_correct"] == summary["assisted"]["missing_total"]
        and summary["assisted"]["wrong_verified"] == 0
    )
    return summary
