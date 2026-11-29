"""DIRECTIVE 007 Task 7: Lumi Agents orchestration regressions.

Covers:
  * tool registry with permission classes and honest unimplemented tools;
  * task planning with step/tool/param validation;
  * deterministic execution with checkpoints and result validation;
  * HUMAN APPROVAL for consequential steps with separation of duties
    (submitter cannot self-approve; tenant admins can);
  * NO autonomous external side effects (external-write refuses);
  * cancellation is final; budgets bound steps; isolation on every route.
"""
from __future__ import annotations

import pytest
from httpx import AsyncClient
from tests.conftest import provision_platform_admin, register_and_login

from lightworld_ai.agents.tools import (
    ToolRegistry,
    ToolSpec,
    default_registry,
    validate_tool_result,
)


class TestToolRegistry:
    def test_default_registry_has_no_external_write_implementation(self) -> None:
        registry = default_registry()
        tools = {tool["name"]: tool for tool in registry.list()}
        assert "text.wordcount" in tools and tools["text.wordcount"]["implemented"]
        assert "math.sum" in tools and tools["math.sum"]["implemented"]
        external = tools["external.http-request"]
        assert external["permission"] == "external-write"
        assert external["consequential"] is True
        assert external["implemented"] is False

    def test_register_rejects_unknown_permission(self) -> None:
        registry = ToolRegistry()
        with pytest.raises(ValueError):
            registry.register(
                ToolSpec(
                    name="x",
                    description="x",
                    permission="sudo",
                    consequential=False,
                )
            )

    def test_result_validation_caps_size(self) -> None:
        ok, _ = validate_tool_result({"n": 1})
        assert ok
        huge = {"blob": "x" * 100_000}
        bad, reason = validate_tool_result(huge)
        assert not bad
        assert "cap" in reason

    def test_param_type_validation(self) -> None:
        registry = default_registry()
        spec = registry.get("text.wordcount")
        ok, _ = spec.validate_params({"text": "hello world"})
        assert ok
        bad, reason = spec.validate_params({"text": 123})
        assert not bad
        assert "must be one of" in reason


class TestPlanningAndExecution:
    async def test_plan_and_execute_deterministic(self, client: AsyncClient) -> None:
        headers = await register_and_login(client, "agents-1@example.com")
        created = await client.post(
            "/api/v1/agents/tasks",
            json={
                "title": "Text analysis",
                "steps": [
                    {"tool": "text.wordcount", "params": {"text": "akwaaba Ghana"}},
                    {"tool": "math.sum", "params": {"numbers": [2, 3, 7]}},
                ],
            },
            headers=headers,
        )
        assert created.status_code == 201, created.text
        task = created.json()
        assert task["status"] == "planning"
        assert len(task["steps"]) == 2

        executed = await client.post(
            f"/api/v1/agents/tasks/{task['task_id']}/execute", headers=headers
        )
        assert executed.status_code == 200, executed.text
        body = executed.json()
        assert body["status"] == "completed"
        assert body["steps_executed_this_pass"] == 2
        results = {s["tool"]: s["result"] for s in body["task"]["steps"]}
        assert results["text.wordcount"] == {"words": 2, "characters": 13}
        assert results["math.sum"] == {"sum": 12.0}

    async def test_unknown_tool_and_bad_params_refused(self, client: AsyncClient) -> None:
        headers = await register_and_login(client, "agents-2@example.com")
        unknown = await client.post(
            "/api/v1/agents/tasks",
            json={"title": "T", "steps": [{"tool": "rm.rf", "params": {}}]},
            headers=headers,
        )
        assert unknown.status_code == 400
        bad_params = await client.post(
            "/api/v1/agents/tasks",
            json={
                "title": "T",
                "steps": [{"tool": "text.wordcount", "params": {"text": 42}}],
            },
            headers=headers,
        )
        assert bad_params.status_code == 400

    async def test_external_write_never_executes(self, client: AsyncClient) -> None:
        """The external-write interface can be PLANNED but can never run:
        it is unimplemented (approval-required) and execution refuses."""
        headers = await register_and_login(client, "agents-3@example.com")
        created = await client.post(
            "/api/v1/agents/tasks",
            json={
                "title": "External call",
                "steps": [
                    {
                        "tool": "external.http-request",
                        "params": {"url": "https://example.org"},
                    }
                ],
            },
            headers=headers,
        )
        assert created.status_code == 201, created.text
        assert created.json()["status"] == "awaiting-approval"

        executed = await client.post(
            f"/api/v1/agents/tasks/{created.json()['task_id']}/execute",
            headers=headers,
        )
        assert executed.status_code == 200
        assert executed.json()["status"] == "awaiting-approval"
        assert "requires human approval" in executed.json()["blocked_reason"]


class TestApprovals:
    async def _consequential_task(
        self, client: AsyncClient, headers: dict
    ) -> str:
        created = await client.post(
            "/api/v1/agents/tasks",
            json={
                "title": "Needs approval",
                "steps": [
                    {"tool": "external.http-request", "params": {"url": "https://x"}}
                ],
            },
            headers=headers,
        )
        assert created.status_code == 201
        return created.json()["task_id"]

    async def test_submitter_cannot_self_approve(
        self, app, client: AsyncClient
    ) -> None:
        headers = await register_and_login(client, "agents-4@example.com")
        task_id = await self._consequential_task(client, headers)
        refused = await client.post(
            f"/api/v1/agents/tasks/{task_id}/approve?step_ordinal=1", headers=headers
        )
        assert refused.status_code in (403, 409)

    async def test_tenant_admin_can_approve(self, app, client: AsyncClient) -> None:

        headers = await register_and_login(client, "agents-5@example.com")
        task_id = await self._consequential_task(client, headers)
        admin_headers = await provision_platform_admin(
            app, client, "agents-approver@example.com"
        )
        approved = await client.post(
            f"/api/v1/agents/tasks/{task_id}/approve?step_ordinal=1",
            headers=admin_headers,
        )
        assert approved.status_code == 200, approved.text
        assert approved.json()["status"] == "approved"

        # Even approved, an UNIMPLEMENTED tool cannot run: the interface
        # refuses honestly rather than faking an external call.
        executed = await client.post(
            f"/api/v1/agents/tasks/{task_id}/execute", headers=headers
        )
        body = executed.json()
        assert body["status"] == "failed"
        assert "no wired implementation" in body["error"]


class TestCancellationAndIsolation:
    async def test_cancel_is_final(self, client: AsyncClient) -> None:
        headers = await register_and_login(client, "agents-6@example.com")
        created = await client.post(
            "/api/v1/agents/tasks",
            json={
                "title": "Cancel me",
                "steps": [{"tool": "math.sum", "params": {"numbers": [1]}}],
            },
            headers=headers,
        )
        task_id = created.json()["task_id"]
        cancelled = await client.post(
            f"/api/v1/agents/tasks/{task_id}/cancel", headers=headers
        )
        assert cancelled.status_code == 200
        assert cancelled.json()["status"] == "cancelled"
        blocked = await client.post(
            f"/api/v1/agents/tasks/{task_id}/execute", headers=headers
        )
        assert blocked.status_code == 409
        assert "never advance" in blocked.json()["detail"]

    async def test_tenant_isolation(self, client: AsyncClient) -> None:
        owner = await register_and_login(client, "agents-7@example.com")
        created = await client.post(
            "/api/v1/agents/tasks",
            json={
                "title": "Private plan",
                "steps": [{"tool": "math.sum", "params": {"numbers": [1]}}],
            },
            headers=owner,
        )
        task_id = created.json()["task_id"]
        intruder = await register_and_login(client, "agents-8@example.com")
        detail = await client.get(f"/api/v1/agents/tasks/{task_id}", headers=intruder)
        assert detail.status_code == 404
        cancelled = await client.post(
            f"/api/v1/agents/tasks/{task_id}/cancel", headers=intruder
        )
        assert cancelled.status_code == 404

    async def test_non_admin_cannot_approve(self, app, client: AsyncClient) -> None:
        submitter = await register_and_login(client, "agents-9@example.com")
        other = await register_and_login(client, "agents-10@example.com")
        created = await client.post(
            "/api/v1/agents/tasks",
            json={
                "title": "Gate",
                "steps": [{"tool": "external.http-request", "params": {}}],
            },
            headers=submitter,
        )
        task_id = created.json()["task_id"]
        refused = await client.post(
            f"/api/v1/agents/tasks/{task_id}/approve?step_ordinal=1", headers=other
        )
        assert refused.status_code in (403, 404)
