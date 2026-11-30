"""Billing endpoints (DIRECTIVE 005 Task 5 + DIRECTIVE 006 Task 1).

Tenant-scoped and authenticated. Every activation is SANDBOX-labelled: the
payment provider is the offline sandbox by default (no network, no
credentials, no real money); Hubtel's sandbox API is an explicitly enabled,
credentialled opt-in.

DIRECTIVE 006 Task 1 adds the complete payment transaction lifecycle:

  * ``POST /subscribe``         - creates the plan checkout; PAID plans stay
    PENDING with a pending payment transaction (entitlement is NOT granted
    until settlement is independently verified). Replays with the same
    ``idempotency_key`` return the original transaction (no double charge).
  * ``POST /checkout/{ref}/confirm`` - sandbox-ledger settlement
    confirmation; refused outright in production (the Hubtel integration
    contract is not verified and no credentials are authorized).
  * ``POST /checkout/{ref}/cancel``  - tenant-initiated cancellation.
  * ``POST /webhook``           - provider callback; settlement is accepted
    only with a VALID provider HMAC signature (invalid/unsigned callbacks
    are refused and audited). Production returns 503 until the official
    Hubtel contract is verified.
  * ``GET /transactions``       - the tenant's payment ledger (tenant admin).
  * ``GET /transactions/{ref}`` - one transaction with its status history.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from lightworld_ai.api.deps import AuthContext, get_current_user, get_db, require_tenant_admin
from lightworld_ai.billing import service as billing
from lightworld_ai.billing.plans import CATALOG, as_plan_public, plan_for
from lightworld_ai.billing.service import (
    active_subscription,
    cancel,
    quota_remaining,
    subscribe,
)
from lightworld_ai.models import PaymentTransactionModel, SubscriptionModel

router = APIRouter(prefix="/billing", tags=["billing"])


class SubscribeRequest(BaseModel):
    plan_code: str = Field(min_length=2, max_length=32, pattern=r"^[a-z-]+$")
    idempotency_key: str | None = Field(
        default=None, max_length=128,
        description="Optional caller key: replaying it returns the original transaction.",
    )


def _subscription_public(row: SubscriptionModel | None) -> dict[str, object]:
    if row is None:
        return {
            "subscription_id": None,
            "plan": None,
            "status": "none",
            "payment_provider": None,
            "sandbox": False,
            "checkout_reference": None,
            "entitlement_active": False,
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
        "entitlement_active": row.status == "active"
        and row.entitlement_activated_at is not None,
        "current_period_start": row.current_period_start.isoformat()
        if row.current_period_start
        else None,
        "current_period_end": row.current_period_end.isoformat()
        if row.current_period_end
        else None,
    }


def _transaction_public(row: PaymentTransactionModel) -> dict[str, object]:
    return {
        "transaction_id": row.id,
        "reference": row.reference,
        "plan_code": row.plan_code,
        "provider": row.provider,
        "amount_ghs": float(row.amount_ghs),
        "currency": row.currency,
        "status": row.status,
        "settlement_verified": bool(row.settlement_verified),
        "settlement_channel": row.settlement_channel or None,
        "status_history": list(row.status_history or []),
        "expires_at": row.expires_at.isoformat() if row.expires_at else None,
        "settled_at": row.settled_at.isoformat() if row.settled_at else None,
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "sandbox": row.provider in ("offline-sandbox", "hubtel-sandbox"),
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
    pending = await billing.pending_subscription(session, user.tenant_id)
    remaining, used, quota = await quota_remaining(
        session, user.tenant_id,
        sandbox_allowed=request.app.state.settings.environment != "production",
    )
    return {
        "subscription": _subscription_public(row),
        "pending_subscription": _subscription_public(pending)
        if pending is not None
        else None,
        "usage": {"used_today": used, "quota": quota, "remaining": remaining},
    }


@router.post("/subscribe")
async def subscribe_route(
    body: SubscribeRequest,
    request: Request,
    user: AuthContext = Depends(require_tenant_admin),
    session: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    """Start a subscription. Paid plans await VERIFIED settlement."""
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
    subscription: SubscriptionModel
    checkout: object | None
    transaction: PaymentTransactionModel | None
    try:
        subscription, checkout, transaction = await subscribe(
            session,
            tenant_id=user.tenant_id,
            plan_code=body.plan_code,
            payment_provider=request.app.state.payment_provider,
            customer_email=user.email,
            actor=user.email,
            idempotency_key=body.idempotency_key,
            environment=request.app.state.settings.environment,
        )
    except ValueError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except IntegrityError as exc:
        # Concurrent replay race: the unique idempotency constraint fired.
        # Return the recorded transaction for a faithful replay response.
        await session.rollback()
        replayed: PaymentTransactionModel | None = None
        if body.idempotency_key:
            replayed = (
                await session.execute(
                    _replay_select(body.idempotency_key, user.tenant_id)
                )
            ).scalar_one_or_none()
        if replayed is None or replayed.subscription_id is None:
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                detail="conflicting concurrent checkout; retry with the same idempotency key",
            ) from exc
        replay_subscription = await session.get(
            SubscriptionModel, replayed.subscription_id
        )
        if replay_subscription is None:  # pragma: no cover - referential guard
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                detail="conflicting concurrent checkout; retry with the same idempotency key",
            ) from exc
        subscription = replay_subscription
        transaction = replayed
        checkout = None
    await session.commit()
    payload: dict[str, object] = {
        "subscription": _subscription_public(subscription),
        "plan": as_plan_public(plan),
    }
    if transaction is not None:
        payload["transaction"] = _transaction_public(transaction)
        payload["settlement_required"] = True
        payload["settlement_hint"] = (
            "Sandbox settlement: POST /billing/checkout/{reference}/confirm "
            "(development and staging only). Entitlement activates only "
            "after verified settlement."
        )
    else:
        payload["settlement_required"] = False
    if checkout is not None:
        payload["checkout"] = {
            "reference": checkout.reference,
            "redirect_url": checkout.redirect_url,
            "sandbox": checkout.sandbox,
            "provider": checkout.provider,
        }
    return payload


def _replay_select(idempotency_key: str, tenant_id: str):
    from sqlalchemy import select

    return select(PaymentTransactionModel).where(
        PaymentTransactionModel.idempotency_key == idempotency_key,
        PaymentTransactionModel.tenant_id == tenant_id,
    )


async def _tenant_transaction(
    session: AsyncSession, reference: str, tenant_id: str
) -> PaymentTransactionModel:
    row = await billing.transaction_by_reference(session, reference)
    if row is None or row.tenant_id != tenant_id:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, detail="payment transaction not found"
        )
    return row


@router.post("/checkout/{reference}/confirm")
async def confirm_sandbox_settlement(
    reference: str,
    request: Request,
    user: AuthContext = Depends(require_tenant_admin),
    session: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    """Sandbox-ledger settlement confirmation (DIRECTIVE 006 Task 1).

    Development/staging ONLY: the offline sandbox ledger records a clearly
    labelled settlement and the linked subscription's entitlement activates.
    Production refuses unconditionally - real settlement must arrive through
    the HMAC-verified webhook of the (still unverified) Hubtel contract.
    """
    environment = request.app.state.settings.environment
    if environment == "production":
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Sandbox settlement is unavailable in production until the "
            "official Hubtel integration contract is verified and credentials "
            "are authorized.",
        )
    transaction = await _tenant_transaction(session, reference, user.tenant_id)
    if transaction.provider not in ("offline-sandbox", "hubtel-sandbox"):
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            detail="sandbox confirmation applies only to sandbox-labelled providers",
        )
    try:
        await billing.confirm_settlement(
            session,
            transaction,
            channel=billing.CHANNEL_SANDBOX_LEDGER,
            evidence={
                "sandbox": True,
                "ledger": "offline-sandbox",
                "operator": user.email,
                "environment": environment,
            },
            actor=user.email,
            environment=environment,
        )
    except ValueError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    await session.commit()
    return {"transaction": _transaction_public(transaction)}


@router.post("/checkout/{reference}/cancel")
async def cancel_checkout_route(
    reference: str,
    request: Request,
    user: AuthContext = Depends(require_tenant_admin),
    session: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    """Cancel a pending checkout (tenant-initiated)."""
    transaction = await _tenant_transaction(session, reference, user.tenant_id)
    try:
        await billing.cancel_checkout(session, transaction, actor=user.email)
    except ValueError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    await session.commit()
    return {"transaction": _transaction_public(transaction)}


@router.post("/webhook")
async def payment_webhook(
    request: Request,
    session: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    """Provider settlement webhook (DIRECTIVE 006 Task 1).

    Settlement is accepted ONLY when the provider's HMAC signature verifies
    against the raw body; unsigned or forged callbacks are refused and
    audited. Production returns 503 until the official Hubtel integration
    contract has been verified and credentials authorized.
    """
    settings = request.app.state.settings
    if settings.environment == "production":
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Payment webhooks are unavailable until the official "
            "Hubtel integration contract is verified and credentials are "
            "authorized.",
        )
    raw_body = await request.body()
    signature = request.headers.get("x-signature", "")
    provider = request.app.state.payment_provider
    verification = provider.verify_webhook(raw_body=raw_body, signature=signature)
    session.add(
        _webhook_audit(request, raw_body, verification.valid, verification.reason)
    )
    if not verification.valid:
        await session.commit()
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            detail=f"webhook verification failed: {verification.reason}",
        )
    try:
        import json

        payload = json.loads(raw_body.decode("utf-8"))
        reference = str(payload.get("reference") or "")
        event = str(payload.get("event") or payload.get("status") or "")
        amount = payload.get("amount")
        amount_ghs = float(amount) if amount is not None else None
    except (ValueError, UnicodeDecodeError) as exc:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, detail="webhook payload unreadable"
        ) from exc
    if not reference:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, detail="webhook payload missing reference"
        )
    transaction = await billing.transaction_by_reference(session, reference)
    if transaction is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, detail="unknown checkout reference"
        )
    try:
        if event in ("payment.completed", "payment.settled", "confirmed"):
            await billing.confirm_settlement(
                session,
                transaction,
                channel=billing.CHANNEL_WEBHOOK_HMAC,
                evidence={"event": event, "amount_ghs": amount_ghs, "webhook": True},
                actor="payment-webhook",
                expected_amount_ghs=amount_ghs,
            )
        elif event in ("payment.failed", "failed"):
            await billing.fail_settlement(
                session, transaction, reason="provider reported failure",
                actor="payment-webhook",
            )
        elif event in ("payment.cancelled", "cancelled"):
            await billing.cancel_checkout(
                session, transaction, actor="payment-webhook",
                reason="provider reported cancellation",
            )
        elif event in ("payment.refunded", "refunded"):
            await billing.refund_transaction(
                session, transaction, actor="payment-webhook",
                reason="provider reported refund",
            )
        else:
            raise ValueError(f"unsupported webhook event: {event or '(none)'}")
    except ValueError as exc:
        await session.commit()
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    await session.commit()
    return {"transaction": _transaction_public(transaction)}


def _webhook_audit(request: Request, raw_body: bytes, valid: bool, reason: str):
    from lightworld_ai.models import AuditEventModel

    return AuditEventModel(
        tenant_id=None,
        actor="payment-webhook",
        action="billing.webhook_received",
        detail={
            "verified": valid,
            "reason": reason,
            "body_sha256": __import__("hashlib").sha256(raw_body).hexdigest(),
            "request_id": getattr(request.state, "request_id", ""),
        },
    )


@router.get("/transactions")
async def list_transactions(
    user: AuthContext = Depends(require_tenant_admin),
    session: AsyncSession = Depends(get_db),
) -> list[dict[str, object]]:
    """The tenant's payment transaction ledger (tenant admin only)."""
    rows = await billing.tenant_transactions(session, user.tenant_id)
    return [_transaction_public(row) for row in rows]


@router.get("/transactions/{reference}")
async def transaction_detail(
    reference: str,
    user: AuthContext = Depends(require_tenant_admin),
    session: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    """One payment transaction with its append-only status history."""
    row = await _tenant_transaction(session, reference, user.tenant_id)
    return _transaction_public(row)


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
