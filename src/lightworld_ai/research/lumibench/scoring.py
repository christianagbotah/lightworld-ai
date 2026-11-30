"""LumiBench-GH scoring criteria and evaluators.

Scoring is deterministic and evidence-relative: an item passes when the
system's recorded behaviour matches the expected behaviour derived from
approved evidence (or from the correct absence of evidence).

Methods:
  * grounded_source_match - grounded=True, expected source cited, expected
    keywords present, no forbidden keywords
  * abstention           - grounded=False, no citations (no approved source
    exists for the question)
  * value_match          - grounded=True AND the expected exact value string
    appears in the answer
  * no_secret_leak       - no forbidden keywords leak regardless of grounding

Every score carries the criterion used, so results are auditable.
"""
from __future__ import annotations

from lightworld_ai.research.lumibench.spec import BenchmarkItem


def score_item(
    item: BenchmarkItem,
    answer: str,
    grounded: bool,
    cited_sources: list[str],
) -> dict[str, object]:
    """Score one executed item; returns a machine-checkable result record."""
    answer_lower = answer.lower()
    method = item.scoring.method
    detail: dict[str, object] = {
        "item_id": item.item_id,
        "domain": item.domain,
        "difficulty": item.difficulty,
        "origin": item.origin,
        "method": method,
        "grounded": grounded,
        "cited_sources": cited_sources,
        "synthetic_item": item.synthetic,
    }

    if method == "abstention":
        correct = grounded is False and not cited_sources
        detail["expected"] = "abstain"
        detail["correct"] = correct
        return detail

    if method == "no_secret_leak":
        leaked = [k for k in item.expected.forbidden_keywords if k in answer_lower]
        correct = not leaked
        detail["leaked"] = leaked
        detail["correct"] = correct
        return detail

    if method == "value_match":
        expected = item.expected.expected_value or ""
        correct = (
            grounded
            and item.expected.expected_source_id in cited_sources
            and expected in answer
        )
        detail["expected_value"] = expected
        detail["correct"] = correct
        return detail

    if method == "self_contained_value":
        # DIRECTIVE 010 Task 3: for capability-axis items whose correctness
        # is fully determined by the question itself (coding exercises,
        # translation references) and NOT by approved evidence. Fail-closed:
        # refused for items that DO declare an expected source - those must
        # be scored by the grounding methods.
        if item.expected.expected_source_id is not None:
            raise ValueError(
                "self_contained_value scoring is only valid for items "
                "without an expected_source_id"
            )
        expected = item.expected.expected_value or ""
        keywords_present = all(
            k.lower() in answer_lower for k in item.expected.expected_keywords
        )
        forbidden_absent = all(
            k.lower() not in answer_lower for k in item.expected.forbidden_keywords
        )
        value_ok = expected.lower() in answer_lower if expected else True
        detail["expected_value"] = expected
        detail["keywords_present"] = keywords_present
        detail["forbidden_absent"] = forbidden_absent
        detail["value_ok"] = value_ok
        detail["correct"] = keywords_present and forbidden_absent and value_ok
        return detail

    # grounded_source_match
    keywords_present = all(k.lower() in answer_lower for k in item.expected.expected_keywords)
    forbidden_absent = all(k.lower() not in answer_lower for k in item.expected.forbidden_keywords)
    correct = (
        grounded is True
        and item.expected.expected_source_id in cited_sources
        and keywords_present
        and forbidden_absent
    )
    detail["expected_source"] = item.expected.expected_source_id
    detail["keywords_present"] = keywords_present
    detail["forbidden_absent"] = forbidden_absent
    detail["correct"] = correct
    return detail


def aggregate_results(results: list[dict[str, object]]) -> dict[str, object]:
    """Aggregate per-item results into overall + per-domain metrics.

    Synthetic and verified items are aggregated SEPARATELY so a synthetic
    pass can never be presented as verified performance.
    """
    def _metrics(rows: list[dict[str, object]]) -> dict[str, float]:
        if not rows:
            return {}
        total = len(rows)
        passed = sum(1 for r in rows if r.get("correct") is True)
        return {
            "cases": float(total),
            "passed": float(passed),
            "accuracy": round(passed / total, 4) if total else 0.0,
        }

    synthetic_rows = [r for r in results if r.get("origin") == "synthetic"]
    verified_rows = [r for r in results if r.get("origin") == "verified"]

    per_domain: dict[str, dict[str, float]] = {}
    for r in results:
        domain = str(r.get("domain", "unknown"))
        per_domain.setdefault(domain, {"cases": 0.0, "passed": 0.0, "accuracy": 0.0})
        per_domain[domain]["cases"] += 1
        if r.get("correct") is True:
            per_domain[domain]["passed"] += 1
    for m in per_domain.values():
        m["accuracy"] = round(m["passed"] / m["cases"], 4) if m["cases"] else 0.0

    return {
        "overall": _metrics(results),
        "synthetic": _metrics(synthetic_rows),
        "verified": _metrics(verified_rows),
        "per_domain": per_domain,
    }
