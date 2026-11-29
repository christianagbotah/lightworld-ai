"""Health/readiness endpoints."""
from __future__ import annotations

from fastapi import APIRouter, Request
from sqlalchemy import text

from lightworld_ai.api.schemas import HealthResponse, ReadinessResponse

router = APIRouter(tags=["system"])


@router.get("/health", response_model=HealthResponse)
async def health() -> HealthResponse:
    return HealthResponse(status="ok")


@router.get("/ready", response_model=ReadinessResponse)
async def ready(request: Request) -> ReadinessResponse:
    checks: dict[str, str] = {}
    try:
        async with request.app.state.engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
        checks["database"] = "ok"
    except Exception as exc:
        checks["database"] = f"unavailable: {exc}"
    checks["chat_provider"] = getattr(request.app.state.chat_provider, "name", "unknown")
    overall = "ready" if checks.get("database") == "ok" else "degraded"
    return ReadinessResponse(status=overall, checks=checks)
