"""Invoice engine (DIRECTIVE 010 Task 7 + DIRECTIVE 011 Task 1).

Aggregates a tenant's subscription plan price and metered usage events
into a customer-facing invoice with an explicit, audited lifecycle:

    draft -> issued -> paid
    draft | issued -> void

Honesty and fail-closed rules (every one of them enforced in code):

  * Tax is NEVER silently invented: ``tax_rate_bps`` (0..3000) is explicit
    input carrying a recorded ``tax_label`` naming its origin. A non-zero
    rate without a label is refused; the statutory rate is a reviewed
    finance decision, not a platform constant.
  * Metered usage events can never be billed twice: every metered line
    records the source usage-event ids, and generation excludes events
    attached to any NON-VOID invoice of the tenant. Voiding releases the
    events (a corrected re-issue is possible); issued/paid keep them
    locked.
  * Chat messages are INCLUDED in plan quotas: the metered unit price
    catalog records 0.0 GHS for ``chat_message`` and the line documents
    volume for capacity planning WITHOUT double-billing. Any future
    non-zero metered price is a reviewed catalog change, visible to the
    customer on the invoice line, never a silent rate change.
  * DUPLICATE SUBSCRIPTION-PERIOD INVOICES ARE IMPOSSIBLE (DIRECTIVE 011
    Task 1): a live (non-void) invoice's period may not overlap another
    live invoice's period of the same tenant - enforced in the service
    layer at generation AND at issuance, backstopped by a PostgreSQL
    exclusion constraint (btree_gist over half-open tstzrange periods).
    Boundary-touching periods (one ends exactly where the next begins)
    remain legal. Concurrent generators race the constraint and the
    loser is refused honestly, never double-billed.
  * FIXED-PRECISION MONEY (DIRECTIVE 011 Task 1): every monetary column
    is ``Numeric(12, 2)`` and every computation runs in Decimal with
    half-up rounding to two places - binary floating point never stores
    or computes pesewa-exact amounts.
  * EXACT PAYMENT-INTENT-TO-INVOICE BINDING (DIRECTIVE 011 Task 1): a
    transaction created through :func:`create_invoice_payment_intent`
    carries ``bound_invoice_id`` and ``paid`` is reachable ONLY with the
    transaction bound to exactly that invoice - another invoice's intent
    (or an unbound subscription transaction) is refused, so settlement
    evidence can never be re-pointed at a different bill.
  * The EFFECTIVE total governs settlement: applied credit notes reduce
    the amount due, and the bound payment intent must match that
    discounted amount to the pesewa.
  * PRODUCTION REFUSES SANDBOX SETTLEMENTS (DIRECTIVE 011 Task 1): when
    ``environment == "production"`` a transaction settled through the
    sandbox ledger (or a sandbox provider) can never mark an invoice
    paid - real money is never simulated into an entitlement.
  * ``paid`` remains settlement-gated: the bound transaction must be
    ``confirmed``, ``settlement_verified`` (independently verified
    settlement), belong to the invoice's tenant and not already settle
    another non-void invoice.
  * Every lifecycle mutation writes an immutable audit event.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import TypedDict

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from lightworld_ai.billing.plans import plan_for
from lightworld_ai.billing.providers import PaymentProvider
from lightworld_ai.models import (
    AuditEventModel,
    CreditNoteModel,
    InvoiceLineModel,
    InvoiceModel,
    PaymentTransactionModel,
    UsageEventModel,
    utcnow,
)

STATUS_DRAFT = "draft"
STATUS_ISSUED = "issued"
STATUS_PAID = "paid"
STATUS_VOID = "void"

VALID_STATUSES = (STATUS_DRAFT, STATUS_ISSUED, STATUS_PAID, STATUS_VOID)

# Statuses that hold a claim on the subscription period. Voiding releases
# the claim (a corrected re-issue is possible); nothing else does.
LIVE_STATUSES = (STATUS_DRAFT, STATUS_ISSUED, STATUS_PAID)

# Allowed transitions for the GENERIC path (fail-closed: anything else
# is refused). ``paid`` is deliberately ABSENT: it is reachable ONLY
# through :func:`mark_paid` (the settlement-gated path).
_TRANSITIONS: dict[str, frozenset[str]] = {
    STATUS_DRAFT: frozenset({STATUS_ISSUED, STATUS_VOID}),
    STATUS_ISSUED: frozenset({STATUS_VOID}),
    STATUS_PAID: frozenset(),
    STATUS_VOID: frozenset(),
}

# Reviewed metered unit-price catalog (GHS). Chat messages are included in
# plan quotas: 0.0 documents usage for capacity planning, never double-
# billing. A future non-zero price is an explicit reviewed catalog change.
METERED_UNIT_PRICES: dict[str, float] = {"chat_message": 0.0}

# Explicit tax bound: 0..3000 basis points (0.00%..30.00%).
MAX_TAX_RATE_BPS = 3000

# Sandbox provider/ledger markers (DIRECTIVE 011 Task 1): production
# refuses settlements that carry either marker.
SANDBOX_PROVIDERS = ("offline-sandbox", "hubtel-sandbox")
CHANNEL_SANDBOX_LEDGER = "sandbox-ledger"

# Invoice payment intents expire on the same clock as subscription
# checkouts: an intent never settled within its TTL is swept to
# ``expired`` by the reconciler and can never settle later.
INTENT_TTL_MINUTES = 120

_KIND_SUBSCRIPTION = "subscription"
_KIND_METERED = "metered"

_TWO_PLACES = Decimal("0.01")
_ZERO = Decimal("0.00")


@dataclass
class _DraftLine:
    """One invoice line under construction (typed, before persistence)."""

    kind: str
    description: str
    quantity: int
    unit_price_ghs: Decimal
    source_usage_event_ids: list[int] = field(default_factory=list)

    @property
    def amount_ghs(self) -> Decimal:
        return _money(Decimal(self.quantity) * self.unit_price_ghs)


class InvoiceError(ValueError):
    """An invoice operation was refused (fail-closed)."""


def _money(value: Decimal) -> Decimal:
    return value.quantize(_TWO_PLACES, rounding=ROUND_HALF_UP)


def _as_decimal(value: object) -> Decimal:
    """Exact Decimal from a float, Decimal or string money value.

    ``Decimal(float)`` would capture the binary expansion; ``str`` gives
    the shortest repr that round-trips, which is what every float in this
    codebase was meant to carry.
    """
    if isinstance(value, Decimal):
        return value
    return Decimal(str(value))


def _tax_label_or_raise(tax_rate_bps: int, tax_label: str) -> str:
    if tax_rate_bps < 0 or tax_rate_bps > MAX_TAX_RATE_BPS:
        raise InvoiceError(
            f"tax_rate_bps must be within 0..{MAX_TAX_RATE_BPS}; "
            f"got {tax_rate_bps}"
        )
    label = tax_label.strip()
    if tax_rate_bps > 0 and not label:
        raise InvoiceError(
            "a non-zero tax rate requires a recorded tax_label naming "
            "its origin (statutory instrument or reviewed decision)"
        )
    return label


def _validate_period(period_start: datetime, period_end: datetime) -> None:
    if period_start >= period_end:
        raise InvoiceError("period_start must be earlier than period_end")


def _periods_overlap(
    start_a: datetime, end_a: datetime, start_b: datetime, end_b: datetime
) -> bool:
    """Half-open interval overlap: [start, end) intersections.

    Boundary-touching periods (``end_a == start_b``) do NOT overlap.
    """
    return start_a < end_b and start_b < end_a


def _normalize_naive(value: datetime) -> datetime:
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


async def _next_invoice_number(
    session: AsyncSession, period_start: datetime
) -> str:
    """INV-YYYYMM-NNNNN: sequential per billing month, unique-constrained.

    The count of existing invoices with the same month prefix defines the
    next sequence; the SQL unique constraint on invoice_number protects
    against concurrent allocation (refused honestly on collision).
    """
    prefix = f"INV-{period_start.strftime('%Y%m')}-"
    rows = (
        (
            await session.execute(
                select(InvoiceModel.invoice_number).where(
                    InvoiceModel.invoice_number.like(f"{prefix}%")
                )
            )
        )
        .scalars()
        .all()
    )
    sequence = 1
    for number in rows:
        try:
            sequence = max(sequence, int(number[len(prefix) :]) + 1)
        except ValueError as exc:  # pragma: no cover - defensive
            raise InvoiceError(
                f"corrupt invoice number sequence near {number}"
            ) from exc
    return f"{prefix}{sequence:05d}"


async def _already_invoiced_usage_ids(
    session: AsyncSession, tenant_id: str
) -> set[int]:
    """Usage-event ids attached to any NON-VOID invoice of this tenant."""
    rows = (
        (
            await session.execute(
                select(InvoiceLineModel.source_usage_event_ids)
                .join(InvoiceModel, InvoiceLineModel.invoice_id == InvoiceModel.id)
                .where(
                    InvoiceModel.tenant_id == tenant_id,
                    InvoiceModel.status != STATUS_VOID,
                    InvoiceLineModel.kind == _KIND_METERED,
                )
            )
        )
        .scalars()
        .all()
    )
    attached: set[int] = set()
    for id_list in rows:
        for raw in id_list or []:
            attached.add(int(raw))
    return attached


async def _overlapping_live_invoice(
    session: AsyncSession,
    *,
    tenant_id: str,
    period_start: datetime,
    period_end: datetime,
    exclude_invoice_id: str | None = None,
) -> InvoiceModel | None:
    """A live (non-void) invoice of the tenant overlapping the period.

    Half-open semantics identical to the PostgreSQL exclusion constraint
    (``tstzrange(period_start, period_end, '[)') WITH &&``), so the
    service-layer refusal and the SQL backstop agree exactly.
    """
    rows = (
        (
            await session.execute(
                select(InvoiceModel).where(
                    InvoiceModel.tenant_id == tenant_id,
                    InvoiceModel.status.in_(LIVE_STATUSES),
                )
            )
        )
        .scalars()
        .all()
    )
    for invoice in rows:
        if exclude_invoice_id is not None and invoice.id == exclude_invoice_id:
            continue
        if _periods_overlap(
            _normalize_naive(invoice.period_start),
            _normalize_naive(invoice.period_end),
            _normalize_naive(period_start),
            _normalize_naive(period_end),
        ):
            return invoice
    return None


def _duplicate_period_error(existing: InvoiceModel) -> InvoiceError:
    return InvoiceError(
        "duplicate subscription-period invoice: live invoice "
        f"{existing.invoice_number} already covers "
        f"{existing.period_start:%Y-%m-%d}..{existing.period_end:%Y-%m-%d} "
        "for this tenant (void it first if the period was billed wrongly)"
    )


async def generate_invoice(
    session: AsyncSession,
    *,
    tenant_id: str,
    period_start: datetime,
    period_end: datetime,
    plan_code: str,
    tax_rate_bps: int,
    tax_label: str = "",
    actor: str,
    notes: str = "",
) -> InvoiceModel:
    """Aggregate plan + usage into a NEW draft invoice (audited).

    DIRECTIVE 011 Task 1: refused when a live invoice of the tenant
    already covers an overlapping subscription period; the PostgreSQL
    exclusion constraint backstops the race between concurrent
    generators.
    """
    _validate_period(period_start, period_end)
    label = _tax_label_or_raise(tax_rate_bps, tax_label)
    plan = plan_for(plan_code)
    if plan is None:
        raise InvoiceError(f"unknown plan code: {plan_code}")

    overlap = await _overlapping_live_invoice(
        session,
        tenant_id=tenant_id,
        period_start=period_start,
        period_end=period_end,
    )
    if overlap is not None:
        raise _duplicate_period_error(overlap)

    # --- subscription line (the plan price for the period) -------------
    unit_price = _as_decimal(plan.price_ghs_month)
    lines: list[_DraftLine] = [
        _DraftLine(
            kind=_KIND_SUBSCRIPTION,
            description=(
                f"{plan.name} plan ({plan_code}) for "
                f"{period_start:%Y-%m-%d} to {period_end:%Y-%m-%d}"
            ),
            quantity=1,
            unit_price_ghs=_money(unit_price),
        )
    ]

    # --- metered lines (un-invoiced usage in the window) ---------------
    window_events = (
        (
            await session.execute(
                select(UsageEventModel)
                .where(
                    UsageEventModel.tenant_id == tenant_id,
                    UsageEventModel.created_at >= period_start,
                    UsageEventModel.created_at < period_end,
                )
                .order_by(UsageEventModel.created_at.asc())
            )
        )
        .scalars()
        .all()
    )
    invoiced_ids = await _already_invoiced_usage_ids(session, tenant_id)
    billable_by_kind: dict[str, list[int]] = {}
    for event in window_events:
        if event.id in invoiced_ids:
            continue
        if event.kind in METERED_UNIT_PRICES:
            billable_by_kind.setdefault(event.kind, []).append(event.id)

    for kind, event_ids in sorted(billable_by_kind.items()):
        lines.append(
            _DraftLine(
                kind=_KIND_METERED,
                description=(
                    f"{kind} usage ({len(event_ids)} events, "
                    f"{period_start:%Y-%m-%d} to {period_end:%Y-%m-%d})"
                ),
                quantity=len(event_ids),
                unit_price_ghs=_money(_as_decimal(METERED_UNIT_PRICES[kind])),
                source_usage_event_ids=list(event_ids),
            )
        )

    # --- totals (Decimal math, 2dp half-up) ----------------------------
    subtotal = Decimal(0)
    for line in lines:
        subtotal += Decimal(line.quantity) * line.unit_price_ghs
    subtotal = _money(subtotal)
    tax = _money(subtotal * Decimal(tax_rate_bps) / Decimal(10000))
    total = _money(subtotal + tax)

    invoice = InvoiceModel(
        id=str(uuid.uuid4()),
        tenant_id=tenant_id,
        invoice_number=await _next_invoice_number(session, period_start),
        period_start=period_start,
        period_end=period_end,
        currency="GHS",
        subtotal_ghs=subtotal,
        tax_rate_bps=tax_rate_bps,
        tax_label=label,
        tax_ghs=tax,
        total_ghs=total,
        status=STATUS_DRAFT,
        notes=notes,
    )
    session.add(invoice)
    for line in lines:
        session.add(
            InvoiceLineModel(
                id=str(uuid.uuid4()),
                invoice_id=invoice.id,
                kind=line.kind,
                description=line.description,
                quantity=line.quantity,
                unit_price_ghs=line.unit_price_ghs,
                amount_ghs=line.amount_ghs,
                source_usage_event_ids=line.source_usage_event_ids,
            )
        )
    session.add(
        AuditEventModel(
            tenant_id=tenant_id,
            actor=actor,
            action="invoice.generated",
            detail={
                "invoice_id": invoice.id,
                "invoice_number": invoice.invoice_number,
                "plan_code": plan_code,
                "line_count": len(lines),
                "metered_events": sum(
                    len(ids) for ids in billable_by_kind.values()
                ),
                "subtotal_ghs": float(invoice.subtotal_ghs),
                "tax_rate_bps": tax_rate_bps,
                "tax_ghs": float(invoice.tax_ghs),
                "total_ghs": float(invoice.total_ghs),
            },
        )
    )
    try:
        await session.commit()
    except IntegrityError as exc:
        # Concurrent generators raced the partial unique index / the
        # exclusion constraint: exactly one invoice wins, the loser is
        # refused honestly instead of double-billing the period.
        await session.rollback()
        overlap = await _overlapping_live_invoice(
            session,
            tenant_id=tenant_id,
            period_start=period_start,
            period_end=period_end,
        )
        if overlap is not None:
            raise _duplicate_period_error(overlap) from exc
        raise InvoiceError(
            "invoice generation refused by a concurrent uniqueness guard "
            "(no double-billing)"
        ) from exc
    await session.refresh(invoice)
    return invoice


async def _get_invoice_or_raise(session: AsyncSession, invoice_id: str) -> InvoiceModel:
    invoice = (
        await session.execute(
            select(InvoiceModel).where(InvoiceModel.id == invoice_id)
            .with_for_update().execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if invoice is None:
        raise InvoiceError("invoice not found")
    return invoice


async def effective_total(session: AsyncSession, invoice: InvoiceModel) -> Decimal:
    """The amount actually due: total minus APPLIED credit notes.

    The settlement gate compares the payment intent against this figure -
    a discounted invoice can only be settled for its discounted amount.
    """
    rows = (
        (
            await session.execute(
                select(CreditNoteModel.amount_ghs).where(
                    CreditNoteModel.applied_invoice_id == invoice.id,
                    CreditNoteModel.status == "applied",
                )
            )
        )
        .scalars()
        .all()
    )
    applied = sum((_as_decimal(value) for value in rows), Decimal(0))
    return _money(_as_decimal(invoice.total_ghs) - applied)


async def transition_invoice(
    session: AsyncSession,
    *,
    invoice_id: str,
    to_status: str,
    actor: str,
    void_reason: str = "",
) -> InvoiceModel:
    """Move an invoice through its audited lifecycle (fail-closed).

    NOTE: ``paid`` is deliberately NOT reachable here - it is only
    reachable through :func:`mark_paid`, which enforces the settlement
    gate. There is exactly one path to ``paid`` in the codebase.

    DIRECTIVE 011 Task 1: issuance additionally verifies that no OTHER
    live invoice of the tenant overlaps this invoice's period (the
    duplicate-period guard), so a draft created before a conflicting
    invoice cannot sneak past generation's check.
    """
    invoice = await _get_invoice_or_raise(session, invoice_id)
    if to_status == STATUS_PAID:
        raise InvoiceError(
            "paid is only reachable through the settlement-gated "
            "mark_paid path"
        )
    allowed = _TRANSITIONS.get(invoice.status, frozenset())
    if to_status not in allowed:
        raise InvoiceError(
            f"illegal transition {invoice.status} -> {to_status} "
            f"(allowed: {sorted(allowed) or 'none'})"
        )

    if to_status == STATUS_ISSUED:
        overlap = await _overlapping_live_invoice(
            session,
            tenant_id=invoice.tenant_id,
            period_start=_normalize_naive(invoice.period_start),
            period_end=_normalize_naive(invoice.period_end),
            exclude_invoice_id=invoice.id,
        )
        if overlap is not None:
            raise _duplicate_period_error(overlap)
        invoice.status = STATUS_ISSUED
        invoice.issued_at = datetime.now(UTC)
        action = "invoice.issued"
        detail: dict[str, object] = {"invoice_id": invoice.id}
    elif to_status == STATUS_VOID:
        if not void_reason.strip():
            raise InvoiceError("voiding an invoice requires a reason")
        invoice.status = STATUS_VOID
        invoice.voided_at = datetime.now(UTC)
        invoice.void_reason = void_reason.strip()[:500]
        action = "invoice.voided"
        detail = {
            "invoice_id": invoice.id,
            "reason": invoice.void_reason,
            "released_usage_events": True,
        }
    else:  # pragma: no cover - defensive (paid is guarded above)
        raise InvoiceError(f"unsupported status transition: {to_status}")

    session.add(
        AuditEventModel(
            tenant_id=invoice.tenant_id,
            actor=actor,
            action=action,
            detail=detail,
        )
    )
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise InvoiceError(
            "invoice transition refused by a concurrent uniqueness guard "
            "(no duplicate subscription-period invoices)"
        ) from exc
    await session.refresh(invoice)
    return invoice


async def create_invoice_payment_intent(
    session: AsyncSession,
    *,
    invoice_id: str,
    actor: str,
    idempotency_key: str = "",
    environment: str = "dev",
    payment_provider: PaymentProvider | None = None,
    customer_email: str = "",
) -> PaymentTransactionModel:
    """Bind a payment intent to ONE issued invoice (DIRECTIVE 011 Task 1).

    The intent's amount is the invoice's EFFECTIVE total at creation time
    (credit notes applied later invalidate the intent's amount and the
    settlement gate refuses it - re-bind honestly). Production requires
    the recorded commercial-readiness approval AND a real provider, so a
    sandbox intent can never exist against production money.
    """
    invoice = await _get_invoice_or_raise(session, invoice_id)
    if invoice.status != STATUS_ISSUED:
        raise InvoiceError(
            f"payment intents bind to issued invoices only; "
            f"invoice {invoice.invoice_number} is {invoice.status}"
        )
    if environment == "production":
        from lightworld_ai.billing.compliance import (
            ComplianceError,
            production_payments_allowed,
        )

        if not await production_payments_allowed(session):
            raise ComplianceError(
                "Invoice payment intents are unavailable in production "
                "until the Hubtel contract-verification review is recorded "
                "and approved (see billing/compliance.py)."
            )
        if payment_provider is not None and payment_provider.name in SANDBOX_PROVIDERS:
            raise ComplianceError(
                "Production payment intents require a real payment "
                "provider, not the sandbox ledger."
            )

    amount = await effective_total(session, invoice)
    if amount <= _ZERO:
        raise InvoiceError(
            "nothing due: applied credit notes cover the invoice total; "
            "no payment intent is created"
        )

    if idempotency_key:
        existing = (
            await session.execute(
                select(PaymentTransactionModel).where(
                    PaymentTransactionModel.tenant_id == invoice.tenant_id,
                    PaymentTransactionModel.idempotency_key == idempotency_key,
                )
            )
        ).scalar_one_or_none()
        if existing is not None:
            if existing.bound_invoice_id != invoice.id:
                raise InvoiceError(
                    "idempotency key already binds a payment intent to a "
                    "different invoice"
                )
            return existing

    if payment_provider is None:
        from lightworld_ai.billing.providers import build_payment_provider
        from lightworld_ai.config import get_settings

        payment_provider = build_payment_provider(get_settings())
    checkout = payment_provider.create_checkout(
        amount_ghs=float(amount),
        plan_code=f"invoice:{invoice.invoice_number}",
        customer_email=customer_email,
    )

    transaction = PaymentTransactionModel(
        id=str(uuid.uuid4()),
        tenant_id=invoice.tenant_id,
        subscription_id=None,
        plan_code=f"invoice:{invoice.invoice_number}",
        provider=checkout.provider,
        reference=checkout.reference,
        idempotency_key=idempotency_key or None,
        amount_ghs=amount,
        currency=invoice.currency,
        status="pending",
        settlement_verified=False,
        settlement_channel="",
        settlement_evidence={},
        status_history=[],
        expires_at=utcnow() + timedelta(minutes=INTENT_TTL_MINUTES),
        bound_invoice_id=invoice.id,
    )
    session.add(transaction)
    session.add(
        AuditEventModel(
            tenant_id=invoice.tenant_id,
            actor=actor,
            action="invoice.payment_intent_created",
            detail={
                "invoice_id": invoice.id,
                "invoice_number": invoice.invoice_number,
                "payment_transaction_id": transaction.id,
                "reference": checkout.reference,
                "provider": checkout.provider,
                "amount_ghs": float(amount),
                "currency": invoice.currency,
                "sandbox": checkout.sandbox,
            },
        )
    )
    await session.commit()
    await session.refresh(transaction)
    return transaction


async def mark_paid(
    session: AsyncSession,
    *,
    invoice_id: str,
    payment_transaction_id: str,
    actor: str,
    environment: str = "dev",
) -> InvoiceModel:
    """Settlement-gated ``paid`` with EXACT intent binding (D011 Task 1).

    Requirements enforced here (fail-closed, under row locks):

      * the bound transaction is the invoice's OWN intent: another
        invoice's intent (or an unbound subscription transaction) can
        never settle this bill (exact payment-intent-to-invoice binding);
      * the transaction belongs to the invoice's tenant;
      * the transaction is ``confirmed`` with ``settlement_verified``
        True (independently verified settlement - the same gate as
        subscription entitlement activation);
      * PRODUCTION refuses sandbox settlements outright;
      * the currency matches and the settled amount equals the invoice's
        EFFECTIVE total (total minus applied credit notes) to the
        pesewa;
      * the transaction does not already settle another non-void invoice
        (no double-charging).
    """
    invoice = await _get_invoice_or_raise(session, invoice_id)
    transaction = (
        await session.execute(
            select(PaymentTransactionModel)
            .where(PaymentTransactionModel.id == payment_transaction_id)
            .with_for_update().execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if transaction is None:
        raise InvoiceError("payment transaction not found")
    if transaction.bound_invoice_id != invoice.id:
        raise InvoiceError(
            "payment intent is not bound to this invoice (exact "
            "payment-intent-to-invoice binding required)"
        )
    if transaction.tenant_id != invoice.tenant_id:
        raise InvoiceError(
            "payment transaction belongs to a different tenant"
        )
    if transaction.status != "confirmed" or not transaction.settlement_verified:
        raise InvoiceError(
            "payment transaction is not confirmed with independently "
            "verified settlement (settlement-gated invoice payment)"
        )
    if environment == "production" and (
        transaction.settlement_channel == CHANNEL_SANDBOX_LEDGER
        or transaction.provider in SANDBOX_PROVIDERS
    ):
        raise InvoiceError(
            "sandbox settlements are refused in production: settlement "
            "must arrive through the verified webhook of a real provider"
        )
    if invoice.status != STATUS_ISSUED:
        raise InvoiceError(f"illegal transition {invoice.status} -> paid; invoice must be issued")
    if transaction.currency != invoice.currency:
        raise InvoiceError("payment currency does not match invoice currency")
    amount = _as_decimal(transaction.amount_ghs)
    due = await effective_total(session, invoice)
    if not amount.is_finite() or not due.is_finite() or amount < 0 or due < 0:
        raise InvoiceError("invalid settlement amount")
    if amount != due:
        raise InvoiceError(
            "payment amount does not match the invoice amount due "
            f"(intent {amount} GHS, due {due} GHS after applied credit notes)"
        )
    clash = (
        await session.execute(
            select(InvoiceModel.id).where(
                InvoiceModel.payment_transaction_id == payment_transaction_id,
                InvoiceModel.status != STATUS_VOID,
                InvoiceModel.id != invoice.id,
            )
        )
    ).scalar_one_or_none()
    if clash is not None:
        raise InvoiceError(
            "payment transaction already settles another invoice "
            "(no double-charging)"
        )

    invoice.status = STATUS_PAID
    invoice.paid_at = datetime.now(UTC)
    invoice.payment_transaction_id = payment_transaction_id
    session.add(
        AuditEventModel(
            tenant_id=invoice.tenant_id,
            actor=actor,
            action="invoice.paid",
            detail={
                "invoice_id": invoice.id,
                "invoice_number": invoice.invoice_number,
                "payment_transaction_id": payment_transaction_id,
                "settlement_channel": transaction.settlement_channel,
                "amount_ghs": float(amount),
                "effective_total_ghs": float(due),
            },
        )
    )
    await session.commit()
    await session.refresh(invoice)
    return invoice


async def void_invoice(
    session: AsyncSession,
    *,
    invoice_id: str,
    reason: str,
    actor: str,
) -> InvoiceModel:
    """Void a draft/issued invoice (audited; releases its usage events)."""
    return await transition_invoice(
        session,
        invoice_id=invoice_id,
        to_status=STATUS_VOID,
        actor=actor,
        void_reason=reason,
    )


async def tenant_invoices(
    session: AsyncSession, tenant_id: str
) -> list[InvoiceModel]:
    rows = (
        (
            await session.execute(
                select(InvoiceModel)
                .where(InvoiceModel.tenant_id == tenant_id)
                .order_by(InvoiceModel.created_at.desc())
            )
        )
        .scalars()
        .all()
    )
    return list(rows)


async def invoice_lines(
    session: AsyncSession, invoice_id: str
) -> list[InvoiceLineModel]:
    rows = (
        (
            await session.execute(
                select(InvoiceLineModel)
                .where(InvoiceLineModel.invoice_id == invoice_id)
                .order_by(InvoiceLineModel.created_at.asc())
            )
        )
        .scalars()
        .all()
    )
    return list(rows)


class InvoicePublicDict(TypedDict):
    """Typed response contract for one invoice (no internal-only fields)."""

    id: str
    tenant_id: str
    invoice_number: str
    period_start: str
    period_end: str
    currency: str
    subtotal_ghs: float
    tax_rate_bps: int
    tax_label: str
    tax_ghs: float
    total_ghs: float
    effective_total_ghs: float
    status: str
    payment_transaction_id: str | None
    notes: str
    issued_at: str | None
    paid_at: str | None
    voided_at: str | None
    void_reason: str
    created_at: str


class InvoiceLinePublicDict(TypedDict):
    """Typed response contract for one invoice line."""

    id: str
    kind: str
    description: str
    quantity: int
    unit_price_ghs: float
    amount_ghs: float
    metered_event_count: int
    created_at: str


def as_invoice_public(
    invoice: InvoiceModel, *, effective: Decimal | None = None
) -> InvoicePublicDict:
    """Public view; ``effective`` is the credit-adjusted amount due."""
    due = _money(effective) if effective is not None else None
    return {
        "id": invoice.id,
        "tenant_id": invoice.tenant_id,
        "invoice_number": invoice.invoice_number,
        "period_start": invoice.period_start.isoformat(),
        "period_end": invoice.period_end.isoformat(),
        "currency": invoice.currency,
        "subtotal_ghs": float(invoice.subtotal_ghs),
        "tax_rate_bps": invoice.tax_rate_bps,
        "tax_label": invoice.tax_label,
        "tax_ghs": float(invoice.tax_ghs),
        "total_ghs": float(invoice.total_ghs),
        "effective_total_ghs": float(due) if due is not None else float(invoice.total_ghs),
        "status": invoice.status,
        "payment_transaction_id": invoice.payment_transaction_id,
        "notes": invoice.notes,
        "issued_at": invoice.issued_at.isoformat() if invoice.issued_at else None,
        "paid_at": invoice.paid_at.isoformat() if invoice.paid_at else None,
        "voided_at": invoice.voided_at.isoformat() if invoice.voided_at else None,
        "void_reason": invoice.void_reason,
        "created_at": invoice.created_at.isoformat(),
    }


def as_line_public(line: InvoiceLineModel) -> InvoiceLinePublicDict:
    return {
        "id": line.id,
        "kind": line.kind,
        "description": line.description,
        "quantity": line.quantity,
        "unit_price_ghs": float(line.unit_price_ghs),
        "amount_ghs": float(line.amount_ghs),
        "metered_event_count": len(line.source_usage_event_ids or []),
        "created_at": line.created_at.isoformat(),
    }
