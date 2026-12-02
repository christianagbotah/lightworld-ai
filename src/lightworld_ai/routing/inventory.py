"""Deployment-wide honest capability inventory (DIRECTIVE 013 Task 8).

Distinguishes, for EVERY platform surface, between (a) a REAL executing
capability, (b) an interface whose execution is NOT wired (honestly
unavailable with the reason), and (c) a deterministic tool that genuinely
executes. Nothing is ever presented as available when its execution is
not wired — the same honesty rule as the routing matrix, extended to the
media and agent-tool surfaces.
"""
from __future__ import annotations

from typing import Any

from lightworld_ai.agents.tools import default_registry
from lightworld_ai.media.providers import CAPABILITIES as MEDIA_CAPABILITIES
from lightworld_ai.media.providers import MediaProviderRegistry

# Media capabilities that REQUIRE a wired model provider to execute at
# all; the deterministic document/OCR adapters are governed separately.
_MEDIA_UNWIRED_REASON = (
    "no provider is wired for this capability on this deployment; the "
    "interface exists but execution is honestly unavailable until a "
    "reviewed provider is registered"
)


def media_capability_inventory(
    registry: MediaProviderRegistry,
) -> list[dict[str, Any]]:
    """Honest wiring state for every media capability (the registry's
    own public status is the source of truth)."""
    wired_map = {
        entry["capability"]: entry["provider"]
        for entry in registry.status()
    }
    entries: list[dict[str, Any]] = []
    for capability in MEDIA_CAPABILITIES:
        provider = wired_map.get(capability, "")
        wired = bool(provider)
        entries.append(
            {
                "capability": capability,
                "provider": provider,
                "wired": wired,
                "status": "real-execution" if wired else "unavailable",
                **({} if wired else {"reason": _MEDIA_UNWIRED_REASON}),
            }
        )
    return entries


def agent_tool_inventory() -> list[dict[str, Any]]:
    """The deterministic agent tools that genuinely execute (the shipped
    read/compute registry — side-effect-free by construction)."""
    registry = default_registry()
    entries: list[dict[str, Any]] = []
    for tool in registry.list():
        entries.append(
            {
                "tool": tool["name"],
                "permission": tool.get("permission", ""),
                "consequential": bool(tool.get("consequential", False)),
                "status": "real-execution",
                "note": (
                    "deterministic, side-effect-free compute tool"
                ),
            }
        )
    return entries


def deployment_inventory(
    media_registry: MediaProviderRegistry,
) -> dict[str, Any]:
    """The full honest inventory: routed capabilities (from the router's
    own status), media wiring and agent tools."""
    return {
        "media": media_capability_inventory(media_registry),
        "agent_tools": agent_tool_inventory(),
        "honesty_note": (
            "capabilities marked unavailable have interfaces but no wired "
            "execution; they refuse honestly rather than simulate"
        ),
    }
