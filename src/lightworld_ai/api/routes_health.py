"""Health/readiness endpoints (extended in DIRECTIVE 006 Task 6).

``/health`` stays a cheap liveness probe. ``/ready`` reports per-subsystem
readiness (database, chat provider, document storage, malware scanner,
email delivery, inference verification) so orchestration health checks and
the monitoring runbook can gate deployments on real signals.
"""
from __future__ import annotations

from pathlib import Path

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

    # DIRECTIVE 006 Task 6: document storage readiness (writable tenant root).
    storage_root = Path(
        str(getattr(request.app.state.settings, "documents_storage_root", ""))
    )
    try:
        probe = storage_root / ".readiness-probe"
        probe.parent.mkdir(parents=True, exist_ok=True)
        probe.write_text("ok", encoding="utf-8")
        probe.unlink(missing_ok=True)
        checks["documents_storage"] = "ok"
    except OSError as exc:
        checks["documents_storage"] = f"unavailable: {exc}"

    # Malware scanner posture (honest: 'none' is a skipped scan, not health).
    scanner = getattr(request.app.state, "malware_scanner", None)
    checks["malware_scanner"] = getattr(scanner, "name", "unknown")

    # Email delivery posture (PR #5 guard honesty).
    mailer = getattr(request.app.state, "mailer", None)
    checks["email_delivery"] = getattr(mailer, "name", "unknown")

    # Local inference evidence tier (when the local gateway is configured).
    provider = request.app.state.chat_provider
    if getattr(provider, "name", "") == "local-open-weight":
        report = provider.verification_report().summary()
        tier = report.get("weights_evidence_tier")
        checks["weights_evidence"] = str(tier)

    overall = "ready" if checks.get("database") == "ok" else "degraded"
    return ReadinessResponse(status=overall, checks=checks)
