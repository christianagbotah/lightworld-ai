"""Subscription management, usage metering, quota enforcement and the
payment transaction lifecycle.

DIRECTIVE 005 Task 5 + DIRECTIVE 006 Task 1. All commercial logic is local
and offline-safe:

  * ``active_plan_for`` - the tenant's ACTIVE subscription plan (default:
    the free tier). A paid subscription only counts once it is BOTH
    ``status == 'active'`` AND entitlement-activated (``entitlement_
    activated_at`` set), which happens exclusively through verified payment
    settlement - an unconfirmed checkout can never lift a quota.
  * ``subscribe`` - records a sandbox-labelled payment intent through the
    configured payment provider abstraction. Paid plans create a PENDING
    subscription plus a pending payment transaction; free downgrades cancel
    without payment.
  * ``create_payment_transaction`` - the idempotency point: the same
    ``idempotency_key`` never produces a second charge (unique constraint,
    replay returns the original transaction).
  * ``confirm_settlement`` - transitions pending -> confirmed ONLY through
    an independently verified settlement channel (webhook HMAC signature or
    a sandbox-ledger confirmation that production refuses) and activates
    the linked subscription's entitlement.
  * ``fail_settlement`` / ``cancel_checkout`` / ``refund_transaction`` /
    ``reconcile_pending_transactions`` - the rest of the lifecycle:
    pending -> confirmed | failed | expired | cancelled, confirmed ->
    refunded, with illegal transitions refused and every transition
    recorded in the append-only status history.
  * ``meter`` / ``daily_usage_for`` / ``quota_remaining`` /
    ``enforce_chat_quota`` - fail-closed quota checks used by the chat route
    BEFORE a message is processed, so quota breaches never consume messages.
"""
from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import uuid4

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from lightworld_ai.billing.plans import DEFAULT_PLAN, USAGE_CHAT_MESSAGE, Plan, plan_for
from lightworld_ai.billing.providers import CheckoutResult, PaymentProvider
from lightworld_ai.models import (
    AuditEventModel,
    PaymentTransactionModel,
    SubscriptionModel,
    TenantModel,
    UsageEventModel,
    utcnow,
)

# Transaction lifecycle states (DIRECTIVE 006 Task 1).
TX_PENDING = "pending"
TX_CONFIRMED = "confirmed"
TX_FAILED = "failed"
TX_EXPIRED = "expired"
TX_CANCELLED = "cancelled"
TX_REFUNDED = "refunded"

# Legal transitions; anything else is refused (fail-closed).
LEGAL_TRANSITIONS: dict[str, set[str]] = {
    TX_PENDING: {TX_CONFIRMED, TX_FAILED, TX_EXPIRED, TX_CANCELLED},
    TX_CONFIRMED: {TX_REFUNDED},
    TX_FAILED: set(),
    TX_EXPIRED: set(),
    TX_CANCELLED: set(),
    TX_REFUNDED: set(),
}

# Checkout intents expire after two hours of inactivity; the reconciler
# sweeps them to ``expired`` so stuck checkouts can never be settled late.
CHECKOUT_TTL_MINUTES = 120

# Settlement channels that independently verify a payment.
CHANNEL_WEBHOOK_HMAC = "webhook-hmac"
CHANNEL_SANDBOX_LEDGER = "sandbox-ledger"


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
    """The tenant's ACTIVE, entitlement-activated subscription.

    DIRECTIVE 006 Task 1: ``entitlement_activated_at`` is part of the
    predicate - a subscription awaiting verified settlement stays pending
    and grants nothing.
    """
    return (
        await session.execute(
            select(SubscriptionModel)
            .where(
                SubscriptionModel.tenant_id == tenant_id,
                SubscriptionModel.status == "active",
                SubscriptionModel.entitlement_activated_at.is_not(None),
                SubscriptionModel.current_period_end > datetime.now(UTC),
            )
            .order_by(SubscriptionModel.created_at.desc(), SubscriptionModel.id.desc())
            .limit(1)
        )
    ).scalar_one_or_none()


async def pending_subscription(
    session: AsyncSession, tenant_id: str
) -> SubscriptionModel | None:
    """The tenant's newest subscription awaiting verified settlement."""
    return (
        await session.execute(
            select(SubscriptionModel)
            .where(
                SubscriptionModel.tenant_id == tenant_id,
                SubscriptionModel.status == "pending",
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


def _history_append(
    transaction: PaymentTransactionModel,
    *,
    from_status: str,
    to_status: str,
    actor: str,
    reason: str = "",
) -> None:
    history = list(transaction.status_history or [])
    history.append(
        {
            "from": from_status,
            "to": to_status,
            "actor": actor,
            "reason": reason,
            "at": datetime.now(UTC).isoformat(),
        }
    )
    transaction.status_history = history


def _transition(
    session: AsyncSession,
    transaction: PaymentTransactionModel,
    *,
    to_status: str,
    actor: str,
    reason: str = "",
) -> PaymentTransactionModel:
    """Apply one legal lifecycle transition (fail-closed)."""
    if to_status not in LEGAL_TRANSITIONS.get(transaction.status, set()):
        raise ValueError(
            f"illegal payment transition: {transaction.status} -> {to_status}"
        )
    previous = transaction.status
    _history_append(
        transaction, from_status=previous, to_status=to_status, actor=actor, reason=reason
    )
    transaction.status = to_status
    transaction.updated_at = utcnow()
    session.add(
        AuditEventModel(
            tenant_id=transaction.tenant_id,
            actor="billing",
            action="billing.payment_transition",
            detail={
                "reference": transaction.reference,
                "from": previous,
                "to": to_status,
                "reason": reason,
                "operator": actor,
            },
        )
    )
    return transaction


async def subscribe(
    session: AsyncSession,
    *,
    tenant_id: str,
    plan_code: str,
    payment_provider: PaymentProvider,
    customer_email: str,
    actor: str,
    idempotency_key: str | None = None,
    environment: str = "dev",
) -> tuple[SubscriptionModel, CheckoutResult | None, PaymentTransactionModel | None]:
    """Start a subscription for the tenant, labelled with payment provenance.

    DIRECTIVE 006 Task 1 (settlement-gated entitlements):

      * free plans activate immediately (no payment, no transaction);
      * paid plans create a PENDING subscription plus a pending payment
        transaction. Entitlement activation happens ONLY in
        :func:`confirm_settlement` after independently verified settlement.

    Idempotency: when ``idempotency_key`` matches an existing transaction
    the ORIGINAL transaction and its subscription are returned unchanged -
    a replayed request can never double-charge.
    """
    plan = plan_for(plan_code)
    if plan is None:
        raise ValueError(f"unknown plan: {plan_code}")

    await lock_tenant(session, tenant_id)

    # Idempotent replay: return the recorded transaction untouched.
    if idempotency_key:
        existing_tx = (
            await session.execute(
                select(PaymentTransactionModel).where(
                    PaymentTransactionModel.idempotency_key == idempotency_key,
                    PaymentTransactionModel.tenant_id == tenant_id,
                )
            )
        ).scalar_one_or_none()
        if existing_tx is not None:
            subscription = (
                await session.get(SubscriptionModel, existing_tx.subscription_id)
                if existing_tx.subscription_id
                else None
            )
            if subscription is None:  # pragma: no cover - referential integrity
                raise ValueError("idempotency key matches an orphaned transaction")
            return subscription, None, existing_tx

    existing = await active_subscription(session, tenant_id)
    if existing is not None and existing.plan == plan.code:
        return existing, None, None
    if existing is not None:
        existing.status = "cancelled"
        existing.updated_at = datetime.now(UTC)

    now = datetime.now(UTC)
    checkout: CheckoutResult | None = None
    provider_name = ""
    reference = ""
    transaction: PaymentTransactionModel | None = None

    if plan.price_ghs_month > 0:
        if environment == "production":
            # DIRECTIVE 009 Task 6: production paid checkouts require the
            # RECORDED, approved Hubtel contract-verification review
            # (fail-closed; see billing/compliance.py). The PR #5
            # commercial guard is retained as the outer belt: no paid
            # activation is reachable in production until the review is
            # recorded AND approved, and even then only through a real
            # (non-sandbox) provider.
            from lightworld_ai.billing.compliance import (
                ComplianceError,
                production_payments_allowed,
            )

            if not await production_payments_allowed(session):
                raise ComplianceError(
                    "Paid subscriptions are unavailable in production until "
                    "the Hubtel contract-verification review is recorded "
                    "and approved by the operator (see "
                    "billing/compliance.py; every unverified item keeps the "
                    "gate closed)."
                )
            if payment_provider.name == "offline-sandbox":
                raise ComplianceError(
                    "Production paid checkouts require a real payment "
                    "provider, not the offline sandbox ledger."
                )
        checkout = payment_provider.create_checkout(
            amount_ghs=plan.price_ghs_month,
            plan_code=plan.code,
            customer_email=customer_email,
        )
        provider_name = checkout.provider
        reference = checkout.reference
        subscription = SubscriptionModel(
            id=str(uuid4()),
            tenant_id=tenant_id,
            plan=plan.code,
            status="pending",
            payment_provider=provider_name,
            checkout_reference=reference,
            current_period_start=None,
            current_period_end=None,
        )
        session.add(subscription)
        await session.flush()
        transaction = PaymentTransactionModel(
            id=str(uuid4()),
            tenant_id=tenant_id,
            subscription_id=subscription.id,
            plan_code=plan.code,
            provider=provider_name,
            reference=reference,
            idempotency_key=idempotency_key,
            amount_ghs=plan.price_ghs_month,
            currency="GHS",
            status=TX_PENDING,
            settlement_verified=False,
            expires_at=now + timedelta(minutes=CHECKOUT_TTL_MINUTES),
        )
        _history_append(
            transaction, from_status="", to_status=TX_PENDING, actor=actor
        )
        session.add(transaction)
    else:
        provider_name = "no-payment-required"
        subscription = SubscriptionModel(
            id=str(uuid4()),
            tenant_id=tenant_id,
            plan=plan.code,
            status="active",
            payment_provider=provider_name,
            checkout_reference="",
            entitlement_activated_at=now,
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
                "sandbox": provider_name in ("offline-sandbox", "hubtel-sandbox"),
                "requires_settlement": plan.price_ghs_month > 0,
                "idempotency_key": idempotency_key or "",
                "operator": actor,
            },
        )
    )
    await session.flush()
    return subscription, checkout, transaction


async def transaction_by_reference(
    session: AsyncSession, reference: str
) -> PaymentTransactionModel | None:
    return (
        await session.execute(
            select(PaymentTransactionModel).where(
                PaymentTransactionModel.reference == reference
            )
        )
    ).scalar_one_or_none()


async def confirm_settlement(
    session: AsyncSession,
    transaction: PaymentTransactionModel,
    *,
    channel: str,
    evidence: dict,
    actor: str,
    expected_amount_ghs: float | None = None,
    subscription_status: str = "active",
    environment: str = "dev",
) -> PaymentTransactionModel:
    """pending -> confirmed through an INDEPENDENTLY VERIFIED channel.

    Requirements enforced here (fail-closed):
      * the transaction is still ``pending`` (expired/failed/cancelled
        transactions can never be settled);
      * the channel is a verifying one (webhook HMAC or sandbox ledger);
      * PRODUCTION refuses the sandbox ledger outright (DIRECTIVE 011
        Task 1: defense-in-depth beneath the route-level refusal - a
        simulated settlement can never confirm a payment, however the
        caller reached this service);
      * when ``expected_amount_ghs`` is supplied it matches the recorded
        amount to the pesewa - a settlement whose amount disagrees with
        the intent is refused and audited, never partially accepted.

    On success the linked subscription's entitlement is activated (status
    becomes ``active`` with ``entitlement_activated_at`` stamped).
    """
    if channel not in (CHANNEL_WEBHOOK_HMAC, CHANNEL_SANDBOX_LEDGER):
        raise ValueError(f"settlement channel does not verify: {channel}")
    if environment == "production" and channel == CHANNEL_SANDBOX_LEDGER:
        raise ValueError(
            "sandbox settlements are refused in production: settlement "
            "must arrive through the HMAC-verified webhook of a real "
            "payment provider"
        )
    if expected_amount_ghs is not None and (
        abs(float(transaction.amount_ghs) - float(expected_amount_ghs)) > 0.009
    ):
        raise ValueError(
            "settlement amount mismatch: intent "
            f"{transaction.amount_ghs:.2f} GHS != evidence {expected_amount_ghs:.2f} GHS"
        )
    _transition(
        session,
        transaction,
        to_status=TX_CONFIRMED,
        actor=actor,
        reason=f"settlement verified via {channel}",
    )
    transaction.settlement_verified = True
    transaction.settlement_channel = channel
    transaction.settlement_evidence = evidence
    transaction.settled_at = utcnow()

    if transaction.subscription_id:
        subscription = await session.get(SubscriptionModel, transaction.subscription_id)
        if subscription is not None and subscription.status == "pending":
            now = utcnow()
            subscription.status = subscription_status
            subscription.entitlement_activated_at = now
            subscription.current_period_start = now
            subscription.current_period_end = now + timedelta(days=30)
            subscription.updated_at = now
            session.add(
                AuditEventModel(
                    tenant_id=subscription.tenant_id,
                    actor="billing",
                    action="billing.entitlement_activated",
                    detail={
                        "plan": subscription.plan,
                        "reference": transaction.reference,
                        "settlement_channel": channel,
                        "sandbox": subscription.payment_provider
                        in ("offline-sandbox", "hubtel-sandbox"),
                    },
                )
            )
    await session.flush()
    return transaction


async def fail_settlement(
    session: AsyncSession,
    transaction: PaymentTransactionModel,
    *,
    reason: str,
    actor: str,
) -> PaymentTransactionModel:
    """pending -> failed (provider reported the payment did not complete)."""
    _transition(session, transaction, to_status=TX_FAILED, actor=actor, reason=reason)
    await _abandon_pending_subscription(session, transaction, reason=reason, actor=actor)
    await session.flush()
    return transaction


async def cancel_checkout(
    session: AsyncSession,
    transaction: PaymentTransactionModel,
    *,
    actor: str,
    reason: str = "cancelled by the tenant",
) -> PaymentTransactionModel:
    """pending -> cancelled (tenant abandoned the checkout)."""
    _transition(session, transaction, to_status=TX_CANCELLED, actor=actor, reason=reason)
    await _abandon_pending_subscription(session, transaction, reason=reason, actor=actor)
    await session.flush()
    return transaction


async def refund_transaction(
    session: AsyncSession,
    transaction: PaymentTransactionModel,
    *,
    actor: str,
    reason: str = "refunded by operator",
) -> PaymentTransactionModel:
    """confirmed -> refunded; the linked entitlement is revoked."""
    # State-machine guard first, then defence-in-depth on settlement proof.
    if transaction.status != TX_CONFIRMED:
        raise ValueError(
            f"illegal payment transition: {transaction.status} -> {TX_REFUNDED}"
        )
    if not transaction.settlement_verified:
        raise ValueError("only settled payments can be refunded")
    _transition(session, transaction, to_status=TX_REFUNDED, actor=actor, reason=reason)
    if transaction.subscription_id:
        subscription = await session.get(SubscriptionModel, transaction.subscription_id)
        if subscription is not None and subscription.status == "active":
            subscription.status = "cancelled"
            subscription.updated_at = utcnow()
            session.add(
                AuditEventModel(
                    tenant_id=subscription.tenant_id,
                    actor="billing",
                    action="billing.entitlement_revoked",
                    detail={
                        "plan": subscription.plan,
                        "reference": transaction.reference,
                        "reason": reason,
                    },
                )
            )
    await session.flush()
    return transaction


async def _abandon_pending_subscription(
    session: AsyncSession,
    transaction: PaymentTransactionModel,
    *,
    reason: str,
    actor: str,
) -> None:
    if transaction.subscription_id:
        subscription = await session.get(SubscriptionModel, transaction.subscription_id)
        if subscription is not None and subscription.status == "pending":
            subscription.status = "cancelled"
            subscription.updated_at = utcnow()
            session.add(
                AuditEventModel(
                    tenant_id=subscription.tenant_id,
                    actor="billing",
                    action="billing.pending_subscription_abandoned",
                    detail={"plan": subscription.plan, "reason": reason},
                )
            )


async def reconcile_pending_transactions(
    session: AsyncSession,
    *,
    ttl_minutes: int = CHECKOUT_TTL_MINUTES,
    actor: str = "reconciler",
) -> dict[str, int]:
    """Payment reconciliation sweep (DIRECTIVE 006 Task 1).

    Every transaction still ``pending`` past its TTL (its own ``expires_at``
    or ``created_at + ttl_minutes``) is moved to ``expired`` and its pending
    subscription is abandoned - a checkout that was never settled cannot
    settle later, and the tenant's state returns to the free tier.
    """
    now = datetime.now(UTC)
    stale = (
        await session.execute(
            select(PaymentTransactionModel).where(
                PaymentTransactionModel.status == TX_PENDING
            )
        )
    ).scalars()
    expired = 0
    for transaction in stale:
        recorded = transaction.expires_at or (
            transaction.created_at + timedelta(minutes=ttl_minutes)
        )
        if recorded.tzinfo is None:
            recorded = recorded.replace(tzinfo=UTC)
        created = transaction.created_at
        if created.tzinfo is None:
            created = created.replace(tzinfo=UTC)
        # The operator-supplied TTL can only SHORTEN the recorded expiry
        # (min): a sweep with a smaller TTL still catches younger rows.
        effective = min(recorded, created + timedelta(minutes=ttl_minutes))
        if effective < now:
            _transition(
                session,
                transaction,
                to_status=TX_EXPIRED,
                actor=actor,
                reason="checkout TTL elapsed without verified settlement",
            )
            await _abandon_pending_subscription(
                session, transaction, reason="checkout expired", actor=actor
            )
            expired += 1
    await session.flush()
    return {"expired": expired}


async def tenant_transactions(
    session: AsyncSession, tenant_id: str, *, limit: int = 100
) -> list[PaymentTransactionModel]:
    result = await session.execute(
        select(PaymentTransactionModel)
        .where(PaymentTransactionModel.tenant_id == tenant_id)
        .order_by(PaymentTransactionModel.created_at.desc())
        .limit(limit)
    )
    return list(result.scalars())


async def billing_summary(session: AsyncSession) -> dict[str, object]:
    """Platform-wide billing aggregates for the admin dashboard."""
    status_counts: dict[str, int] = {}
    for tx_status in (
        TX_PENDING,
        TX_CONFIRMED,
        TX_FAILED,
        TX_EXPIRED,
        TX_CANCELLED,
        TX_REFUNDED,
    ):
        total = await session.execute(
            select(func.count())
            .select_from(PaymentTransactionModel)
            .where(PaymentTransactionModel.status == tx_status)
        )
        status_counts[tx_status] = int(total.scalar_one())

    month_start = datetime.now(UTC).replace(
        day=1, hour=0, minute=0, second=0, microsecond=0
    )
    settled_month = await session.execute(
        select(func.coalesce(func.sum(PaymentTransactionModel.amount_ghs), 0.0)).where(
            PaymentTransactionModel.status == TX_CONFIRMED,
            PaymentTransactionModel.settled_at >= month_start,
        )
    )
    refunded_total = await session.execute(
        select(func.coalesce(func.sum(PaymentTransactionModel.amount_ghs), 0.0)).where(
            PaymentTransactionModel.status == TX_REFUNDED
        )
    )
    plan_counts: dict[str, int] = {}
    for plan_code in ("free", "pro", "business"):
        total = await session.execute(
            select(func.count())
            .select_from(SubscriptionModel)
            .where(
                SubscriptionModel.plan == plan_code,
                SubscriptionModel.status == "active",
                SubscriptionModel.entitlement_activated_at.is_not(None),
            )
        )
        plan_counts[plan_code] = int(total.scalar_one())
    return {
        "transactions_by_status": status_counts,
        "settled_ghs_this_month": round(float(settled_month.scalar_one()), 2),
        "refunded_ghs_total": round(float(refunded_total.scalar_one()), 2),
        "currency": "GHS",
        "active_entitlements_by_plan": plan_counts,
        "note": (
            "Sandbox-labelled amounts are simulated locally and are not real "
            "revenue; production payment settlement is disabled until the "
            "Hubtel integration contract is verified."
        ),
    }


async def cancel(
    session: AsyncSession, *, tenant_id: str, actor: str
) -> SubscriptionModel | None:
    await lock_tenant(session, tenant_id)
    row = await active_subscription(session, tenant_id)
    if row is None:
        # Also cancel a subscription still awaiting settlement so the tenant
        # never carries a zombie pending record (DIRECTIVE 006 Task 1).
        pending = await pending_subscription(session, tenant_id)
        if pending is not None:
            pending.status = "cancelled"
            pending.updated_at = datetime.now(UTC)
            session.add(
                AuditEventModel(
                    tenant_id=tenant_id,
                    actor="billing",
                    action="billing.pending_cancelled",
                    detail={"plan": pending.plan, "operator": actor},
                )
            )
            await session.flush()
            return pending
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


def plan_or_none(code: str) -> Plan | None:
    return plan_for(code)
