"""Capability-routing API (DIRECTIVE 008 Task 2).

Two authenticated endpoints in front of the capability router:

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

from lightworld_ai.api.deps import AuthContext, get_current_user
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
