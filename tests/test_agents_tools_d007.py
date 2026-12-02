"""DIRECTIVE 013 Task 8: genuine deterministic agent capability tools."""

from __future__ import annotations

import pytest

from lightworld_ai.agents.tools import (
    AgentToolError,
    default_registry,
)


async def test_table_stats_tool_computes_column_statistics() -> None:
    registry = default_registry()
    tool = registry.get("table.stats")
    ok, err = tool.validate_params(
        {"csv": "product,price\nfan,180\nradio,95\nlamp,60", "column": "price"}
    )
    assert ok, err
    result = await tool.handler(
        {"csv": "product,price\nfan,180\nradio,95\nlamp,60", "column": "price"}
    )
    assert result["count"] == 3
    assert result["sum"] == 335
    assert result["mean"] == round(335 / 3, 6)
    assert result["min"] == 60 and result["max"] == 180


async def test_table_stats_tool_refuses_non_numeric_and_ragged() -> None:
    registry = default_registry()
    tool = registry.get("table.stats")
    with pytest.raises(AgentToolError):
        await tool.handler(
            {"csv": "a,b\n1,x", "column": "b"}
        )
    with pytest.raises(AgentToolError):
        await tool.handler(
            {"csv": "a,b\n1,2,3", "column": "b"}
        )
    with pytest.raises(AgentToolError):
        await tool.handler({"csv": "a,b\n1,2", "column": "c"})


async def test_text_summary_tool_is_deterministic_extractive() -> None:
    registry = default_registry()
    tool = registry.get("text.summary")
    text = (
        "The levy took effect in 2021. It covers registered traders. "
        "The rate is 5 percent. Filing is monthly."
    )
    result = await tool.handler({"text": text, "max_sentences": 2})
    assert 1 <= result["selected"] <= 2
    assert "deterministic" in result["method"]
    assert result["note"]


async def test_date_difference_tool_computes_calendar_days() -> None:
    registry = default_registry()
    tool = registry.get("date.difference")
    result = await tool.handler(
        {"start": "2026-01-01", "end": "2026-12-02"}
    )
    assert result["days"] == 335
    assert result["weeks"] == 47
    with pytest.raises(AgentToolError):
        await tool.handler({"start": "2026-13-01", "end": "2026-12-02"})
    with pytest.raises(AgentToolError):
        await tool.handler({"start": "2026-12-02", "end": "2026-01-01"})


# ----------------------------------------------------------------------
# Deployment-wide honest inventory (interfaces vs real execution)
# ----------------------------------------------------------------------

from lightworld_ai.media.providers import MediaProviderRegistry  # noqa: E402
from lightworld_ai.routing.inventory import (  # noqa: E402
    agent_tool_inventory,
    deployment_inventory,
    media_capability_inventory,
)


def test_media_inventory_marks_unwired_as_unavailable() -> None:
    inventory = media_capability_inventory(MediaProviderRegistry())
    assert inventory, "the media capability list is not empty"
    for entry in inventory:
        assert entry["status"] == "unavailable"
        assert entry["wired"] is False
        assert "no provider is wired" in entry["reason"]


def test_agent_tool_inventory_lists_real_deterministic_tools() -> None:
    tools = {t["tool"] for t in agent_tool_inventory()}
    assert {
        "text.wordcount", "math.sum", "table.stats",
        "text.summary", "date.difference",
    } <= tools
    for tool in agent_tool_inventory():
        assert tool["status"] == "real-execution"


def test_deployment_inventory_carries_the_honesty_note() -> None:
    inventory = deployment_inventory(MediaProviderRegistry())
    assert "never" in inventory["honesty_note"] or "honestly" in inventory["honesty_note"]
    assert inventory["media"] and inventory["agent_tools"]
