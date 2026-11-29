"""Billing endpoints (DIRECTIVE 005 Task 5): plans, subscription, sandbox checkout.

Tenant-scoped and authenticated. Every activation is SANDBOX-labelled: the
payment provider is the offline sandbox by default (no network, no
credentials, no real money); Hubtel's sandbox API is an explicitly enabled,
credentialled opt-in. Usage and quota state is exposed to the user.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from lightworld_ai.api.deps import AuthContext, get_current_user, get_db, require_tenant_admin
from lightworld_ai.billing.plans import CATALOG, as_plan_public, plan_for
from lightworld_ai.billing.service import (
    active_subscription,
    cancel,
    quota_remaining,
    subscribe,
)
from lightworld_ai.models import SubscriptionModel

router = APIRouter(prefix="/billing", tags=["billing"])


class SubscribeRequest(BaseModel):
    plan_code: str = Field(min_length=2, max_length=32, pattern=r"^[a-z-]+$")


def _subscription_public(row: SubscriptionModel | None) -> dict[str, object]:
    if row is None:
        return {
            "subscription_id": None,
            "plan": None,
            "status": "none",
            "payment_provider": None,
            "sandbox": False,
            "checkout_reference": None,
            "current_period_start": None,
            "current_period_end": None,
        }
    return {
        "subscription_id": row.id,
        "plan": row.plan,
        "status": row.status,
        # Sandbox labelling: offline-sandbox/hubtel-sandbox activations are
        # sandbox intents, never real payments.
        "payment_provider": row.payment_provider or None,
        "sandbox": row.payment_provider
        in ("offline-sandbox", "hubtel-sandbox"),
        "checkout_reference": row.checkout_reference or None,
        "current_period_start": row.current_period_start.isoformat()
        if row.current_period_start
        else None,
        "current_period_end": row.current_period_end.isoformat()
        if row.current_period_end
        else None,
    }


@router.get("/plans")
async def list_plans(
    _user: AuthContext = Depends(get_current_user),
) -> list[dict[str, object]]:
    """The public plan catalog (quotas and GHS labels)."""
    return [as_plan_public(plan) for plan in CATALOG]


@router.get("/subscription")
async def get_subscription(
    request: Request,
    user: AuthContext = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    """The tenant's subscription state plus today's usage and quota."""
    row = await active_subscription(session, user.tenant_id)
    remaining, used, quota = await quota_remaining(
        session, user.tenant_id,
        sandbox_allowed=request.app.state.settings.environment != "production",
    )
    return {
        "subscription": _subscription_public(row),
        "usage": {"used_today": used, "quota": quota, "remaining": remaining},
    }


@router.post("/subscribe")
async def subscribe_route(
    body: SubscribeRequest,
    request: Request,
    user: AuthContext = Depends(require_tenant_admin),
    session: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    """Activate a plan through the configured (default: offline sandbox) provider."""
    plan = plan_for(body.plan_code)
    if plan is None:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, detail=f"unknown plan: {body.plan_code}"
        )
    if plan.price_ghs_month > 0 and request.app.state.settings.environment == "production":
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Paid subscriptions are unavailable until payment settlement is verified.",
        )
    try:
        subscription, checkout = await subscribe(
            session,
            tenant_id=user.tenant_id,
            plan_code=body.plan_code,
            payment_provider=request.app.state.payment_provider,
            customer_email=user.email,
            actor=user.email,
        )
    except ValueError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    await session.commit()
    payload: dict[str, object] = {
        "subscription": _subscription_public(subscription),
        "plan": as_plan_public(plan),
    }
    if checkout is not None:
        payload["checkout"] = {
            "reference": checkout.reference,
            "redirect_url": checkout.redirect_url,
            "sandbox": checkout.sandbox,
            "provider": checkout.provider,
        }
    return payload


@router.post("/cancel")
async def cancel_route(
    user: AuthContext = Depends(require_tenant_admin),
    session: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    """Cancel the active subscription (quota falls back to the free tier)."""
    row = await cancel(session, tenant_id=user.tenant_id, actor=user.email)
    if row is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, detail="no active subscription"
        )
    await session.commit()
    return {"subscription": _subscription_public(row)}
