"""Subscription management, usage metering and quota enforcement.

DIRECTIVE 005 Task 5. All commercial logic is local and offline-safe:

  * ``active_plan_for`` - the tenant's ACTIVE subscription plan (default:
    the free tier for tenants without a subscription row).
  * ``subscribe`` - records a sandbox-labelled payment intent through the
    configured payment provider abstraction and activates the plan. Free
    downgrades cancel without payment.
  * ``cancel`` - cancels the active subscription (billing stops; quota
    falls back to the free tier).
  * ``meter`` - append-only usage event (one row per metered action).
  * ``daily_usage_for`` - the tenant's metered usage for the current UTC day.
  * ``quota_remaining`` / ``enforce_chat_quota`` - fail-closed quota checks
    used by the chat route BEFORE a message is processed, so quota breaches
    never consume messages.
"""
from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import uuid4

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from lightworld_ai.billing.plans import DEFAULT_PLAN, USAGE_CHAT_MESSAGE, plan_for
from lightworld_ai.billing.providers import CheckoutResult, PaymentProvider
from lightworld_ai.models import (
    AuditEventModel,
    SubscriptionModel,
    TenantModel,
    UsageEventModel,
)


async def lock_tenant(session: AsyncSession, tenant_id: str) -> None:
    """Serialize quota and subscription decisions on the existing tenant row in PostgreSQL."""
    result = await session.execute(
        select(TenantModel.id).where(TenantModel.id == tenant_id).with_for_update()
    )
    if result.scalar_one_or_none() is None:
        raise LookupError("tenant not found")


async def active_subscription(
    session: AsyncSession, tenant_id: str
) -> SubscriptionModel | None:
    return (
        await session.execute(
            select(SubscriptionModel)
            .where(
                SubscriptionModel.tenant_id == tenant_id,
                SubscriptionModel.status == "active",
                SubscriptionModel.current_period_end > datetime.now(UTC),
            )
            .order_by(SubscriptionModel.created_at.desc(), SubscriptionModel.id.desc())
            .limit(1)
        )
    ).scalar_one_or_none()


async def active_plan_for(
    session: AsyncSession, tenant_id: str, *, sandbox_allowed: bool = True
) -> str:
    row = await active_subscription(session, tenant_id)
    if row is None or not sandbox_allowed:
        return DEFAULT_PLAN.code
    plan = plan_for(row.plan)
    return plan.code if plan else DEFAULT_PLAN.code


async def subscribe(
    session: AsyncSession,
    *,
    tenant_id: str,
    plan_code: str,
    payment_provider: PaymentProvider,
    customer_email: str,
    actor: str,
) -> tuple[SubscriptionModel, CheckoutResult | None]:
    """Activate a plan for the tenant, labelled with the payment provenance."""
    plan = plan_for(plan_code)
    if plan is None:
        raise ValueError(f"unknown plan: {plan_code}")

    await lock_tenant(session, tenant_id)
    existing = await active_subscription(session, tenant_id)
    if existing is not None:
        if existing.plan == plan.code:
            return existing, None
        existing.status = "cancelled"
        existing.updated_at = datetime.now(UTC)

    now = datetime.now(UTC)
    checkout: CheckoutResult | None = None
    provider_name = ""
    reference = ""
    if plan.price_ghs_month > 0:
        checkout = payment_provider.create_checkout(
            amount_ghs=plan.price_ghs_month,
            plan_code=plan.code,
            customer_email=customer_email,
        )
        provider_name = checkout.provider
        reference = checkout.reference
    else:
        provider_name = "no-payment-required"

    subscription = SubscriptionModel(
        id=str(uuid4()),
        tenant_id=tenant_id,
        plan=plan.code,
        status="active",
        payment_provider=provider_name,
        checkout_reference=reference,
        current_period_start=now,
        current_period_end=now + timedelta(days=30),
    )
    session.add(subscription)
    session.add(
        AuditEventModel(
            tenant_id=tenant_id,
            actor="billing",
            action="billing.subscribe",
            detail={
                "plan": plan.code,
                "payment_provider": provider_name,
                "checkout_reference": reference,
                "sandbox": True,
                "operator": actor,
            },
        )
    )
    await session.flush()
    return subscription, checkout


async def cancel(
    session: AsyncSession, *, tenant_id: str, actor: str
) -> SubscriptionModel | None:
    await lock_tenant(session, tenant_id)
    row = await active_subscription(session, tenant_id)
    if row is None:
        return None
    row.status = "cancelled"
    row.updated_at = datetime.now(UTC)
    session.add(
        AuditEventModel(
            tenant_id=tenant_id,
            actor="billing",
            action="billing.cancel",
            detail={"plan": row.plan, "operator": actor},
        )
    )
    await session.flush()
    return row


async def meter(
    session: AsyncSession,
    *,
    tenant_id: str,
    user_id: str,
    kind: str = USAGE_CHAT_MESSAGE,
    quantity: int = 1,
) -> None:
    session.add(
        UsageEventModel(
            tenant_id=tenant_id,
            user_id=user_id,
            kind=kind,
            quantity=quantity,
        )
    )
    await session.flush()


async def daily_usage_for(
    session: AsyncSession, tenant_id: str, *, kind: str = USAGE_CHAT_MESSAGE
) -> int:
    """The tenant's metered usage for the current UTC day (sum of quantities)."""
    since = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    total = await session.execute(
        select(func.coalesce(func.sum(UsageEventModel.quantity), 0)).where(
            UsageEventModel.tenant_id == tenant_id,
            UsageEventModel.kind == kind,
            UsageEventModel.created_at >= since,
        )
    )
    return int(total.scalar_one())


async def quota_remaining(
    session: AsyncSession, tenant_id: str, *, sandbox_allowed: bool = True
) -> tuple[int, int, int]:
    """(remaining, used, quota) for the tenant's plan for the current UTC day."""
    plan_code = await active_plan_for(session, tenant_id, sandbox_allowed=sandbox_allowed)
    plan = plan_for(plan_code) or DEFAULT_PLAN
    used = await daily_usage_for(session, tenant_id)
    remaining = max(0, plan.daily_chat_messages - used)
    return remaining, used, plan.daily_chat_messages


async def enforce_chat_quota(
    session: AsyncSession, tenant_id: str, *, sandbox_allowed: bool = True
) -> None:
    """Fail-closed quota check BEFORE a chat message is processed.

    Raises LookupError with a descriptive message when the daily quota for
    the tenant's plan is exhausted (the chat route maps it to HTTP 429).
    """
    await lock_tenant(session, tenant_id)
    remaining, used, quota = await quota_remaining(
        session, tenant_id, sandbox_allowed=sandbox_allowed
    )
    if remaining <= 0:
        raise LookupError(
            f"daily chat quota exhausted ({used}/{quota} messages used); "
            "upgrade the subscription plan or wait for the next UTC day"
        )
