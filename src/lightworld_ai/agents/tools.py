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
    return registry
