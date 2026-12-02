"""Capability-routing API (DIRECTIVE 008 Task 2).

Authenticated endpoints in front of the capability router:

* ``GET /routing/capabilities`` - the honest capability matrix plus the
  registered model surface (user-facing selector data for the Task 6
  UI; no capability or model is ever fabricated as available);

* ``POST /routing/analyze`` - classify a message and report the routing
  decision (capability, handler, availability, confidence, signals, and
  the honest refusal reason when the capability is unavailable). The
  full capability matrix is also returned so clients can render honest
  capability states.
* ``POST /routing/calculate`` - execute the verified dual-method
  calculation tool directly (deterministic calculations route here).

Both require an authenticated user. Nothing here fabricates capability:
unavailable capabilities say so, and the calculation tool only accepts
pure arithmetic (refusing non-arithmetic input fail-closed).
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from lightworld_ai.api.deps import AuthContext, get_current_user, get_db
from lightworld_ai.models import ModelRecordModel
from lightworld_ai.routing.calculations import (
    CalculationError,
    calculate,
)
from lightworld_ai.routing.router import LumiRouter, build_router

router = APIRouter(prefix="/routing", tags=["routing"])


class RoutingAnalyzeRequest(BaseModel):
    message: str = Field(min_length=1, max_length=4000)
    attachment_kinds: list[str] | None = Field(default=None, max_length=16)


class CalculateRequest(BaseModel):
    expression: str = Field(min_length=1, max_length=200)


def _router_for(request: Request) -> LumiRouter:
    capability_router: LumiRouter | None = getattr(
        request.app.state, "capability_router", None
    )
    if capability_router is None:
        capability_router = build_router(request.app.state)
        request.app.state.capability_router = capability_router
    return capability_router


@router.post("/analyze")
async def analyze(
    body: RoutingAnalyzeRequest,
    request: Request,
    user: AuthContext = Depends(get_current_user),
) -> dict[str, object]:
    capability_router = _router_for(request)
    decision = capability_router.route(
        body.message, attachment_kinds=body.attachment_kinds
    )
    return {
        "decision": decision.to_dict(),
        "capabilities": capability_router.status(),
    }


@router.get("/capabilities")
async def capabilities(
    request: Request,
    user: AuthContext = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    """The honest capability matrix plus the registered model surface.

    The user-facing selector surface for the DIRECTIVE 008 Task 6 UI:
    * capabilities: the seven platform capabilities with availability
      and the honest refusal reason when unavailable;
    * models: the REGISTERED models with their qualification status -
      no model is claimed "serving" (none is approved for production);
      the two hosted baselines are recorded exactly as their negative
      qualification results state.
    """
    capability_router = _router_for(request)
    rows = (
        await session.execute(
            select(ModelRecordModel).order_by(ModelRecordModel.model_id)
        )
    ).scalars()
    models = [
        {
            "model_id": row.model_id,
            "name": row.name,
            "family": row.family,
            "status": row.status,
            "weights_source": row.weights_source,
            "license_reference": row.license_reference,
            "qualification": (row.parameters or {}).get("qualification", ""),
        }
        for row in rows
    ]
    # DIRECTIVE 013 Task 8: the deployment-wide honest inventory — media
    # capabilities distinguish wired real execution from interface-only
    # surfaces, and the deterministic agent tools that genuinely execute
    # are listed with their permission classes.
    from lightworld_ai.routing.inventory import deployment_inventory

    inventory = deployment_inventory(request.app.state.media_provider_registry)
    return {
        "capabilities": capability_router.status(),
        "models": models,
        "serving": {
            "provider": "deterministic-grounded",
            "note": (
                "Answers are grounded through the deterministic offline "
                "provider; no neural model is approved for production "
                "serving yet."
            ),
        },
        "media": inventory["media"],
        "agent_tools": inventory["agent_tools"],
        "honesty_note": inventory["honesty_note"],
    }


@router.post("/calculate")
async def calculate_endpoint(
    body: CalculateRequest,
    request: Request,
    user: AuthContext = Depends(get_current_user),
) -> dict[str, object]:
    _router_for(request)
    try:
        result = calculate(body.expression)
    except CalculationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from exc
    return {"result": result.to_dict()}
