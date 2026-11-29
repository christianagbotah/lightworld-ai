"""Lumi Agents endpoints (DIRECTIVE 007 Task 7).

Tenant-scoped, authenticated. The default registry ships deterministic,
side-effect-free tools only; consequential steps demand a recorded
approval from a different operator; cancelled tasks never advance; every
transition is audited.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from lightworld_ai.agents import runtime as agent_runtime
from lightworld_ai.agents.tools import AgentToolError, ToolRegistry
from lightworld_ai.agents.tools import default_registry as _default_registry
from lightworld_ai.api.deps import AuthContext, get_current_user, get_db

router = APIRouter(prefix="/agents", tags=["lumi-agents"])


def _registry() -> ToolRegistry:
    """The shipped tool registry (deterministic tools only).

    Operators may register additional tools on app.state in deployment
    code; this endpoint always lists the registry actually in effect.
    """
    return _default_registry()


class StepInput(BaseModel):
    tool: str = Field(min_length=1, max_length=64)
    params: dict = Field(default_factory=dict)


class TaskCreate(BaseModel):
    title: str = Field(min_length=1, max_length=255)
    steps: list[StepInput] = Field(min_length=1, max_length=25)


@router.get("/tools")
async def list_tools() -> dict[str, object]:
    """The tool registry with permission classes and honesty labels."""
    return {
        "tools": _registry().list(),
        "note": (
            "external-write tools are refused unless an operator registers "
            "an authorized implementation; consequential steps always "
            "require a recorded human approval from a different operator."
        ),
    }


@router.post("/tasks", status_code=status.HTTP_201_CREATED)
async def create_task(
    body: TaskCreate,
    user: AuthContext = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    try:
        task = await agent_runtime.create_task(
            session,
            registry=_registry(),
            tenant_id=user.tenant_id,
            user_id=user.user_id,
            actor_email=user.email,
            title=body.title,
            steps=[{"tool": s.tool, "params": s.params} for s in body.steps],
        )
    except AgentToolError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    await session.commit()
    steps = await agent_runtime.task_steps(session, user.tenant_id, task.id)
    return agent_runtime.public_task(task, steps)


@router.get("/tasks")
async def list_tasks(
    user: AuthContext = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    from sqlalchemy import select

    from lightworld_ai.models import AgentTaskModel

    rows = (
        await session.execute(
            select(AgentTaskModel)
            .where(AgentTaskModel.tenant_id == user.tenant_id)
            .order_by(AgentTaskModel.created_at.desc())
        )
    ).scalars()
    tasks: list[dict[str, object]] = []
    for row in rows:
        steps = await agent_runtime.task_steps(session, user.tenant_id, row.id)
        tasks.append(agent_runtime.public_task(row, steps))
    return {"tasks": tasks}


@router.get("/tasks/{task_id}")
async def task_detail(
    task_id: str,
    user: AuthContext = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    try:
        task = await agent_runtime.tenant_task(session, user.tenant_id, task_id)
        steps = await agent_runtime.task_steps(session, user.tenant_id, task_id)
    except AgentToolError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return agent_runtime.public_task(task, steps)


@router.post("/tasks/{task_id}/approve")
async def approve_step(
    task_id: str,
    step_ordinal: int,
    user: AuthContext = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    """Record a human approval for one consequential step.

    The approver must differ from the task submitter (separation of
    duties). Tenant administrators only.
    """
    from lightworld_ai.roles import PLATFORM_ROLES, TENANT_ADMIN_ROLES

    if user.role not in (TENANT_ADMIN_ROLES | PLATFORM_ROLES):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            detail="approvals require a tenant administrator",
        )
    try:
        from lightworld_ai.models import AgentTaskModel

        if user.role in PLATFORM_ROLES:
            # Platform admins are global operators: they may approve a task
            # in any tenant, still under separation of duties.
            task = await session.get(AgentTaskModel, task_id)
            if task is None:
                raise AgentToolError("task not found")
            task_tenant = task.tenant_id
        else:
            task = await agent_runtime.tenant_task(session, user.tenant_id, task_id)
            task_tenant = user.tenant_id
        step = await agent_runtime.grant_approval(
            session,
            tenant_id=task_tenant,
            task_id=task_id,
            step_ordinal=step_ordinal,
            approver_id=user.user_id,
            approver_email=user.email,
            submitter_id=task.user_id,
        )
    except AgentToolError as exc:
        code = (
            status.HTTP_404_NOT_FOUND
            if "not found" in str(exc)
            else status.HTTP_409_CONFLICT
        )
        raise HTTPException(code, detail=str(exc)) from exc
    await session.commit()
    return {"step_ordinal": step.ordinal, "tool": step.tool, "status": step.status}


@router.post("/tasks/{task_id}/execute")
async def execute_task(
    task_id: str,
    user: AuthContext = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    try:
        result = await agent_runtime.execute_task(
            session,
            registry=_registry(),
            tenant_id=user.tenant_id,
            task_id=task_id,
            actor_email=user.email,
        )
    except AgentToolError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    await session.commit()
    task = await agent_runtime.tenant_task(session, user.tenant_id, task_id)
    steps = await agent_runtime.task_steps(session, user.tenant_id, task_id)
    return {**result, "task": agent_runtime.public_task(task, steps)}


@router.post("/tasks/{task_id}/cancel")
async def cancel_task(
    task_id: str,
    user: AuthContext = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    try:
        task = await agent_runtime.cancel_task(
            session,
            tenant_id=user.tenant_id,
            task_id=task_id,
            actor_email=user.email,
        )
    except AgentToolError as exc:
        code = (
            status.HTTP_404_NOT_FOUND
            if "not found" in str(exc)
            else status.HTTP_409_CONFLICT
        )
        raise HTTPException(code, detail=str(exc)) from exc
    await session.commit()
    steps = await agent_runtime.task_steps(session, user.tenant_id, task.id)
    return agent_runtime.public_task(task, steps)
