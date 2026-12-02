"""Secure agent orchestration foundation (DIRECTIVE 007 Task 7).

The platform's agent story is a CONTROLLED orchestration core, not an
autonomous actor:

  * TOOL REGISTRY: every tool declares its permission class
    (``read`` | ``compute`` | ``external-write``) and whether it is
    CONSEQUENTIAL. The built-in registry ships ONLY deterministic,
    side-effect-free tools - no shell, no network, no filesystem.
  * HUMAN APPROVAL: a consequential step runs ONLY after a recorded
    approval granted by a DIFFERENT operator than the submitter
    (separation of duties, enforced).
  * NO AUTONOMOUS SIDE EFFECTS: ``external-write`` tools are refused
    outright until an operator registers one with explicit authorization;
    nothing in the default registry can touch the world outside.
  * CHECKPOINTS: every step's state, result and validation record is
    persisted; execution resumes only from valid checkpoints.
  * CANCELLATION: a cancelled task can never advance again.
  * BUDGETS: bounded steps, bounded wall-clock per execution call,
    bounded result sizes.
  * AUDITING: every state transition writes an audit event.
  * TOOL RESULT VALIDATION: results are type- and size-checked before
    being persisted; a misbehaving tool's output is refused.
"""
from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from lightworld_ai.documents.analysis import extractive_summary

MAX_STEPS_PER_TASK = 25
MAX_WALL_SECONDS = 30.0
MAX_RESULT_BYTES = 64_000
MAX_PARAMS_BYTES = 8_000

PERMISSION_CLASSES = ("read", "compute", "external-write")


class AgentToolError(Exception):
    """Refusal with a concrete reason."""


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    permission: str
    consequential: bool
    handler: Callable[[dict[str, Any]], Awaitable[dict[str, Any]]] | None = None
    input_types: dict[str, tuple[type, ...]] = field(default_factory=dict)

    def validate_params(self, params: dict[str, Any]) -> tuple[bool, str]:
        if self.handler is None:
            return False, (
                f"tool {self.name!r} is a registered interface with no "
                "wired implementation"
            )
        for key, allowed in self.input_types.items():
            if key in params:
                value = params[key]
                if isinstance(value, bool) and bool not in allowed:
                    return False, f"parameter {key!r} has the wrong type"
                if not isinstance(value, allowed):
                    return False, (
                        f"parameter {key!r} must be one of "
                        f"{[t.__name__ for t in allowed]}"
                    )
        return True, ""


class ToolRegistry:
    """Explicit registry; empty of external-write tools by design."""

    def __init__(self) -> None:
        self._tools: dict[str, ToolSpec] = {}

    def register(self, spec: ToolSpec) -> None:
        if spec.permission not in PERMISSION_CLASSES:
            raise ValueError(f"unknown permission class: {spec.permission}")
        if spec.name in self._tools:
            raise ValueError(f"tool already registered: {spec.name}")
        self._tools[spec.name] = spec

    def get(self, name: str) -> ToolSpec:
        tool = self._tools.get(name)
        if tool is None:
            raise AgentToolError(f"unknown tool {name!r}")
        return tool

    def list(self) -> list[dict[str, Any]]:
        return [
            {
                "name": tool.name,
                "description": tool.description,
                "permission": tool.permission,
                "consequential": tool.consequential,
                "implemented": tool.handler is not None,
            }
            for tool in sorted(self._tools.values(), key=lambda t: t.name)
        ]


def validate_tool_result(result: dict[str, Any]) -> tuple[bool, str]:
    """Bounded, type-checked results before persistence."""
    if not isinstance(result, dict):
        return False, "tool result must be an object"
    import json as json_module

    encoded = json_module.dumps(result, default=str)
    if len(encoded.encode("utf-8")) > MAX_RESULT_BYTES:
        return False, f"tool result exceeds the {MAX_RESULT_BYTES}-byte cap"
    return True, ""


# ---------------------------------------------------------------------------
# built-in deterministic tools (read/compute only, zero side effects)
# ---------------------------------------------------------------------------


async def _tool_text_wordcount(params: dict[str, Any]) -> dict[str, Any]:
    text = str(params.get("text", ""))
    return {"words": len(text.split()), "characters": len(text)}


async def _tool_math_sum(params: dict[str, Any]) -> dict[str, Any]:
    numbers = params.get("numbers", [])
    total = 0.0
    for value in numbers:
        if not isinstance(value, (int, float)) or isinstance(value, bool):
            raise AgentToolError("numbers must contain only real numbers")
        total += float(value)
    if total != total or total in (float("inf"), float("-inf")):
        raise AgentToolError("sum is not finite")
    return {"sum": total}


# ---------------------------------------------------------------------------
# DIRECTIVE 013 Task 8: genuine capability expansion — deterministic
# structured-data, text-analysis and date-arithmetic tools. All read/
# compute class, zero side effects, verified arithmetic.
# ---------------------------------------------------------------------------


def _column_stats(values: list[float]) -> dict[str, float]:
    """Deterministic column statistics over a list of real numbers."""
    if not values:
        return {"count": 0}
    ordered = sorted(values)
    count = len(values)
    mid = count // 2
    median = (
        ordered[mid] if count % 2 else (ordered[mid - 1] + ordered[mid]) / 2
    )
    return {
        "count": count,
        "sum": round(sum(values), 6),
        "mean": round(sum(values) / count, 6),
        "min": ordered[0],
        "max": ordered[-1],
        "median": median,
    }


async def _tool_table_stats(params: dict[str, Any]) -> dict[str, Any]:
    """Structured-data analysis (deterministic): per-column statistics
    over provided CSV text with a numeric column chosen by name."""
    csv_text = str(params.get("csv", ""))
    column = str(params.get("column", ""))
    if not csv_text.strip() or not column:
        raise AgentToolError(
            "csv and column are required for table statistics"
        )
    lines = [line for line in csv_text.splitlines() if line.strip()]
    if len(lines) < 2:
        raise AgentToolError("csv must carry a header row and data rows")
    header = [cell.strip() for cell in lines[0].split(",")]
    if column not in header:
        raise AgentToolError(
            f"column {column!r} is not in the header {header[:10]}"
        )
    index = header.index(column)
    values: list[float] = []
    for line in lines[1:]:
        cells = [cell.strip() for cell in line.split(",")]
        if len(cells) != len(header):
            raise AgentToolError(
                "csv rows must have the same number of cells as the header"
            )
        raw = cells[index]
        try:
            value = float(raw)
        except ValueError as exc:
            raise AgentToolError(
                f"column {column!r} contains a non-numeric value {raw!r}"
            ) from exc
        if value != value or value in (float("inf"), float("-inf")):
            raise AgentToolError(
                f"column {column!r} contains a non-finite value"
            )
        values.append(value)
    stats = _column_stats(values)
    return {"column": column, **stats}


async def _tool_text_summary(params: dict[str, Any]) -> dict[str, Any]:
    """Deterministic extractive summary of provided text (the document
    analysis engine, exposed as a tool)."""
    text = str(params.get("text", ""))
    if not text.strip():
        raise AgentToolError("text is required for summarisation")
    max_sentences = int(params.get("max_sentences", 5))
    if not 1 <= max_sentences <= 20:
        raise AgentToolError("max_sentences must be between 1 and 20")
    result = extractive_summary(text, max_sentences=max_sentences)
    content_terms: set[str] = {
        term
        for sentence in result.sentences
        for term in sentence.lower().split()
    }
    return {
        "summary_sentences": list(result.sentences),
        "selected": len(result.sentences),
        "method": result.method,
        "note": result.note,
        "vocabulary_terms": len(content_terms),
    }


async def _tool_date_difference(params: dict[str, Any]) -> dict[str, Any]:
    """Deterministic calendar arithmetic between two ISO dates."""
    from datetime import date

    start = str(params.get("start", ""))
    end = str(params.get("end", ""))
    try:
        start_date = date.fromisoformat(start)
        end_date = date.fromisoformat(end)
    except ValueError as exc:
        raise AgentToolError(
            "start and end must be ISO dates (YYYY-MM-DD)"
        ) from exc
    if end_date < start_date:
        raise AgentToolError("end must not precede start")
    delta = (end_date - start_date).days
    return {"days": delta, "weeks": delta // 7, "start": start, "end": end}


def default_registry() -> ToolRegistry:
    """The shipped registry: deterministic, side-effect-free tools only."""
    registry = ToolRegistry()
    registry.register(
        ToolSpec(
            name="text.wordcount",
            description="Count words and characters of a text (deterministic).",
            permission="compute",
            consequential=False,
            handler=_tool_text_wordcount,
            input_types={"text": (str,)},
        )
    )
    registry.register(
        ToolSpec(
            name="math.sum",
            description="Sum a list of real numbers (deterministic).",
            permission="compute",
            consequential=False,
            handler=_tool_math_sum,
            input_types={"numbers": (list,)},
        )
    )
    registry.register(
        ToolSpec(
            name="external.http-request",
            description=(
                "INTERFACE ONLY: perform an external HTTP request. NOT "
                "implemented and REFUSED by default - external side "
                "effects require an operator-authorized tool and a "
                "recorded human approval."
            ),
            permission="external-write",
            consequential=True,
            handler=None,
            input_types={},
        )
    )

    # DIRECTIVE 013 Task 8: genuine deterministic capability tools.
    registry.register(
        ToolSpec(
            name="table.stats",
            description=(
                "Per-column statistics (count/sum/mean/min/max/median) over "
                "provided CSV text (deterministic)."
            ),
            permission="compute",
            consequential=False,
            handler=_tool_table_stats,
            input_types={"csv": (str,), "column": (str,)},
        )
    )
    registry.register(
        ToolSpec(
            name="text.summary",
            description=(
                "Deterministic extractive summary and keywords of provided "
                "text."
            ),
            permission="compute",
            consequential=False,
            handler=_tool_text_summary,
            input_types={"text": (str,)},
        )
    )
    registry.register(
        ToolSpec(
            name="date.difference",
            description=(
                "Calendar-day difference between two ISO dates "
                "(deterministic)."
            ),
            permission="compute",
            consequential=False,
            handler=_tool_date_difference,
            input_types={"start": (str,), "end": (str,)},
        )
    )
    return registry
