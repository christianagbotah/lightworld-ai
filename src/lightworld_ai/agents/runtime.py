"""Agent task runtime: planning, checkpoints, approvals, budgets, auditing
(DIRECTIVE 007 Task 7)."""
from __future__ import annotations

import time
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from lightworld_ai.agents.tools import (
    MAX_PARAMS_BYTES,
    MAX_STEPS_PER_TASK,
    MAX_WALL_SECONDS,
    AgentToolError,
    ToolRegistry,
    validate_tool_result,
)
from lightworld_ai.models import AgentApprovalModel, AgentStepModel, AgentTaskModel

TASK_STATUSES = (
    "planning",
    "awaiting-approval",
    "running",
    "completed",
    "cancelled",
    "failed",
)


async def create_task(
    session: AsyncSession,
    *,
    registry: ToolRegistry,
    tenant_id: str,
    user_id: str,
    actor_email: str,
    title: str,
    steps: list[dict[str, Any]],
) -> AgentTaskModel:
    """Validate and persist a plan. Steps referencing unknown tools,
    oversized params or exceeding the step budget refuse BEFORE anything
    is stored. Consequential steps are marked approval-required at rest."""
    import json as json_module

    if not steps:
        raise AgentToolError("a plan requires at least one step")
    if len(steps) > MAX_STEPS_PER_TASK:
        raise AgentToolError(
            f"plan exceeds the {MAX_STEPS_PER_TASK}-step budget"
        )
    validated: list[tuple[str, dict[str, Any], bool]] = []
    for index, step in enumerate(steps, start=1):
        tool_name = str(step.get("tool", ""))
        try:
            spec = registry.get(tool_name)
        except AgentToolError as exc:
            raise AgentToolError(f"step {index}: {exc}") from exc
        params = dict(step.get("params", {}))
        if len(json_module.dumps(params, default=str).encode("utf-8")) > MAX_PARAMS_BYTES:
            raise AgentToolError(f"step {index}: params exceed the size cap")
        ok, reason = spec.validate_params(params)
        if not ok and spec.handler is not None:
            raise AgentToolError(f"step {index}: {reason}")
        # Unimplemented tools are planned as approval-required AND will
        # refuse at execution with their concrete reason.
        consequential = spec.consequential or spec.handler is None
        validated.append((tool_name, params, consequential))

    task = AgentTaskModel(
        id=str(uuid.uuid4()),
        tenant_id=tenant_id,
        user_id=user_id,
        title=title[:255],
        status="awaiting-approval" if any(c for _t, _p, c in validated) else "planning",
        budget={"max_steps": MAX_STEPS_PER_TASK, "max_wall_seconds": MAX_WALL_SECONDS},
    )
    session.add(task)
    for ordinal, (tool_name, params, consequential) in enumerate(validated, start=1):
        session.add(
            AgentStepModel(
                task_id=task.id,
                tenant_id=tenant_id,
                ordinal=ordinal,
                tool=tool_name,
                params=params,
                status="approval-required" if consequential else "pending",
            )
        )
    session.add(
        _audit(
            tenant_id,
            actor_email,
            "agents.task_created",
            {"task_id": task.id, "steps": len(validated), "title": task.title},
        )
    )
    await session.flush()
    return task


def _audit(tenant_id: str, actor: str, action: str, detail: dict[str, Any]):
    from lightworld_ai.models import AuditEventModel

    return AuditEventModel(
        tenant_id=tenant_id, actor=actor, action=action, detail=detail
    )


async def task_steps(
    session: AsyncSession, tenant_id: str, task_id: str
) -> list[AgentStepModel]:
    rows = await session.execute(
        select(AgentStepModel)
        .where(AgentStepModel.task_id == task_id, AgentStepModel.tenant_id == tenant_id)
        .order_by(AgentStepModel.ordinal)
    )
    return list(rows.scalars())


async def tenant_task(
    session: AsyncSession, tenant_id: str, task_id: str
) -> AgentTaskModel:
    row = await session.get(AgentTaskModel, task_id)
    if row is None or row.tenant_id != tenant_id:
        raise AgentToolError("task not found")
    return row


async def request_approval(
    session: AsyncSession,
    *,
    tenant_id: str,
    task: AgentTaskModel,
    step: AgentStepModel,
    requested_by: str,
) -> AgentApprovalModel:
    approval = AgentApprovalModel(
        id=str(uuid.uuid4()),
        tenant_id=tenant_id,
        task_id=task.id,
        step_id=step.id,
        requested_by=requested_by,
        scope=f"{step.tool}:step-{step.ordinal}",
    )
    session.add(approval)
    return approval


async def grant_approval(
    session: AsyncSession,
    *,
    tenant_id: str,
    task_id: str,
    step_ordinal: int,
    approver_id: str,
    approver_email: str,
    submitter_id: str,
) -> AgentStepModel:
    """Record a human approval for one step. Separation of duties: the
    approver must NOT be the submitter. Unimplemented tools can never be
    approved into existence."""
    task = await tenant_task(session, tenant_id, task_id)
    if task.status in ("cancelled", "failed", "completed"):
        raise AgentToolError(f"task is {task.status}; approvals are closed")
    steps = await task_steps(session, tenant_id, task_id)
    step = next((s for s in steps if s.ordinal == step_ordinal), None)
    if step is None:
        raise AgentToolError("step not found")
    if approver_id == submitter_id:
        raise AgentToolError(
            "separation of duties: the task submitter cannot approve their "
            "own consequential step"
        )
    if step.status == "succeeded":
        raise AgentToolError("step already succeeded")
    step.status = "approved"
    approval = (
        await session.execute(
            select(AgentApprovalModel).where(
                AgentApprovalModel.task_id == task_id,
                AgentApprovalModel.step_id == step.id,
            )
        )
    ).scalar_one_or_none()
    if approval is None:
        approval = AgentApprovalModel(
            id=str(uuid.uuid4()),
            tenant_id=tenant_id,
            task_id=task_id,
            step_id=step.id,
            requested_by=submitter_id,
        )
        session.add(approval)
    approval.granted = True
    approval.granted_by = approver_id
    approval.granted_at = datetime.now(UTC)
    session.add(
        _audit(
            tenant_id,
            approver_email,
            "agents.step_approved",
            {"task_id": task_id, "step": step_ordinal, "tool": step.tool},
        )
    )
    # The task leaves awaiting-approval only when no step still demands it.
    remaining = [s for s in steps if s.status == "approval-required" and s.id != step.id]
    if task.status == "awaiting-approval" and not remaining:
        task.status = "planning"
    await session.flush()
    return step


async def execute_task(
    session: AsyncSession,
    *,
    registry: ToolRegistry,
    tenant_id: str,
    task_id: str,
    actor_email: str,
) -> dict[str, Any]:
    """Run runnable steps until blocked, done, cancelled or over budget.

    Checkpoint discipline: every step's transition is persisted before the
    next runs; the wall-clock budget aborts the pass honestly mid-way.
    """
    started = time.monotonic()
    task = await tenant_task(session, tenant_id, task_id)
    if task.status == "cancelled":
        raise AgentToolError("task is cancelled; it can never advance again")
    if task.status in ("completed", "failed"):
        raise AgentToolError(f"task is already {task.status}")
    steps = await task_steps(session, tenant_id, task_id)
    executed = 0
    blocked_reason = ""
    for step in steps:
        if time.monotonic() - started > MAX_WALL_SECONDS:
            blocked_reason = "wall-clock budget exhausted; resuming later is safe"
            break
        if step.status in ("succeeded", "failed", "skipped"):
            continue
        if step.status == "approval-required":
            approval = (
                await session.execute(
                    select(AgentApprovalModel).where(
                        AgentApprovalModel.task_id == task.id,
                        AgentApprovalModel.step_id == step.id,
                        AgentApprovalModel.granted.is_(True),
                    )
                )
            ).scalar_one_or_none()
            if approval is None:
                blocked_reason = (
                    f"step {step.ordinal} requires human approval "
                    f"({step.tool}); task paused at a checkpoint"
                )
                task.status = "awaiting-approval"
                break
        try:
            spec = registry.get(step.tool)
            ok, reason = spec.validate_params(dict(step.params or {}))
            if not ok:
                raise AgentToolError(reason)
            step.status = "running"
            await session.flush()
            result = await spec.handler(dict(step.params or {}))  # type: ignore[misc]
            valid, vreason = validate_tool_result(result)
            if not valid:
                raise AgentToolError(f"tool result rejected: {vreason}")
            step.result = result
            step.validation = {"method": "type+size-cap-v1", "passed": True}
            step.status = "succeeded"
        except (AgentToolError, ValueError, TypeError, KeyError) as exc:
            step.status = "failed"
            step.validation = {"method": "type+size-cap-v1", "passed": False}
            step.result = {"error": str(exc)[:480]}
            task.status = "failed"
            task.error = f"step {step.ordinal} failed: {exc}"[:480]
            task.finished_at = datetime.now(UTC)
            session.add(
                _audit(
                    tenant_id,
                    actor_email,
                    "agents.step_failed",
                    {"task_id": task.id, "step": step.ordinal, "error": str(exc)[:200]},
                )
            )
            await session.flush()
            return {"status": "failed", "task_id": task.id, "error": task.error}
        executed += 1
        task.current_step = step.ordinal
        await session.flush()
    else:
        task.status = "completed"
        task.finished_at = datetime.now(UTC)
        session.add(
            _audit(
                tenant_id,
                actor_email,
                "agents.task_completed",
                {"task_id": task.id, "steps_executed": executed},
            )
        )
    if blocked_reason and task.status not in ("failed", "completed"):
        task.status = "awaiting-approval"
    await session.flush()
    return {
        "status": task.status,
        "task_id": task.id,
        "steps_executed_this_pass": executed,
        "blocked_reason": blocked_reason,
    }


async def cancel_task(
    session: AsyncSession,
    *,
    tenant_id: str,
    task_id: str,
    actor_email: str,
) -> AgentTaskModel:
    task = await tenant_task(session, tenant_id, task_id)
    if task.status in ("completed", "failed", "cancelled"):
        raise AgentToolError(f"task is already {task.status}")
    task.status = "cancelled"
    task.finished_at = datetime.now(UTC)
    steps = await task_steps(session, tenant_id, task_id)
    for step in steps:
        if step.status in ("pending", "approval-required", "approved"):
            step.status = "skipped"
    session.add(
        _audit(
            tenant_id,
            actor_email,
            "agents.task_cancelled",
            {"task_id": task_id},
        )
    )
    await session.flush()
    return task


def public_task(task: AgentTaskModel, steps: list[AgentStepModel]) -> dict[str, Any]:
    return {
        "task_id": task.id,
        "title": task.title,
        "status": task.status,
        "current_step": task.current_step,
        "budget": dict(task.budget or {}),
        "error": task.error,
        "steps": [
            {
                "ordinal": s.ordinal,
                "tool": s.tool,
                "status": s.status,
                "result": dict(s.result or {}),
                "validation": dict(s.validation or {}),
            }
            for s in steps
        ],
    }
