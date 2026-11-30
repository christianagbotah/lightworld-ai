"""Invoice engine (DIRECTIVE 010 Task 7 - commercial infrastructure).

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
  * ``paid`` is settlement-gated: the linked payment transaction must
    belong to the same tenant, be ``confirmed``, be
    ``settlement_verified`` (independently verified settlement - the same
    gate as subscription entitlements) and not already bound to another
    non-void invoice.
  * Every lifecycle mutation writes an immutable audit event.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import TypedDict

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from lightworld_ai.billing.plans import plan_for
from lightworld_ai.models import (
    AuditEventModel,
    InvoiceLineModel,
    InvoiceModel,
    PaymentTransactionModel,
    UsageEventModel,
)

STATUS_DRAFT = "draft"
STATUS_ISSUED = "issued"
STATUS_PAID = "paid"
STATUS_VOID = "void"

VALID_STATUSES = (STATUS_DRAFT, STATUS_ISSUED, STATUS_PAID, STATUS_VOID)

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

_KIND_SUBSCRIPTION = "subscription"
_KIND_METERED = "metered"

_TWO_PLACES = Decimal("0.01")


@dataclass
class _DraftLine:
    """One invoice line under construction (typed, before persistence)."""

    kind: str
    description: str
    quantity: int
    unit_price_ghs: float
    source_usage_event_ids: list[int] = field(default_factory=list)

    @property
    def amount_ghs(self) -> float:
        return _money(
            Decimal(self.quantity) * Decimal(str(self.unit_price_ghs))
        )


class InvoiceError(ValueError):
    """An invoice operation was refused (fail-closed)."""


def _money(value: Decimal) -> float:
    return float(value.quantize(_TWO_PLACES, rounding=ROUND_HALF_UP))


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
    """Aggregate plan + usage into a NEW draft invoice (audited)."""
    _validate_period(period_start, period_end)
    label = _tax_label_or_raise(tax_rate_bps, tax_label)
    plan = plan_for(plan_code)
    if plan is None:
        raise InvoiceError(f"unknown plan code: {plan_code}")

    # --- subscription line (the plan price for the period) -------------
    lines: list[_DraftLine] = [
        _DraftLine(
            kind=_KIND_SUBSCRIPTION,
            description=(
                f"{plan.name} plan ({plan_code}) for "
                f"{period_start:%Y-%m-%d} to {period_end:%Y-%m-%d}"
            ),
            quantity=1,
            unit_price_ghs=plan.price_ghs_month,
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
                unit_price_ghs=METERED_UNIT_PRICES[kind],
                source_usage_event_ids=list(event_ids),
            )
        )

    # --- totals (Decimal math, 2dp half-up) ----------------------------
    subtotal = Decimal(0)
    for line in lines:
        subtotal += Decimal(line.quantity) * Decimal(str(line.unit_price_ghs))
    subtotal = subtotal.quantize(_TWO_PLACES, rounding=ROUND_HALF_UP)
    tax = (
        subtotal * Decimal(tax_rate_bps) / Decimal(10000)
    ).quantize(_TWO_PLACES, rounding=ROUND_HALF_UP)
    total = (subtotal + tax).quantize(_TWO_PLACES, rounding=ROUND_HALF_UP)

    invoice = InvoiceModel(
        id=str(uuid.uuid4()),
        tenant_id=tenant_id,
        invoice_number=await _next_invoice_number(session, period_start),
        period_start=period_start,
        period_end=period_end,
        currency="GHS",
        subtotal_ghs=_money(subtotal),
        tax_rate_bps=tax_rate_bps,
        tax_label=label,
        tax_ghs=_money(tax),
        total_ghs=_money(total),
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
                "subtotal_ghs": invoice.subtotal_ghs,
                "tax_rate_bps": tax_rate_bps,
                "tax_ghs": invoice.tax_ghs,
                "total_ghs": invoice.total_ghs,
            },
        )
    )
    await session.commit()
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
    await session.commit()
    await session.refresh(invoice)
    return invoice


async def mark_paid(
    session: AsyncSession,
    *,
    invoice_id: str,
    payment_transaction_id: str,
    actor: str,
) -> InvoiceModel:
    """Settlement-gated ``paid``: verified-confirmed transaction required.

    The transaction must belong to the invoice's tenant, be ``confirmed``
    with ``settlement_verified`` True (independently verified settlement -
    the same gate as subscription entitlement activation) and must not
    already settle another non-void invoice (no double-charging).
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
    if transaction.tenant_id != invoice.tenant_id:
        raise InvoiceError(
            "payment transaction belongs to a different tenant"
        )
    if transaction.status != "confirmed" or not transaction.settlement_verified:
        raise InvoiceError(
            "payment transaction is not confirmed with independently "
            "verified settlement (settlement-gated invoice payment)"
        )
    if invoice.status != STATUS_ISSUED:
        raise InvoiceError(f"illegal transition {invoice.status} -> paid; invoice must be issued")
    if transaction.currency != invoice.currency:
        raise InvoiceError("payment currency does not match invoice currency")
    amount = Decimal(str(transaction.amount_ghs))
    total = Decimal(str(invoice.total_ghs))
    if not amount.is_finite() or not total.is_finite() or amount < 0 or total < 0:
        raise InvoiceError("invalid settlement amount")
    if amount != total:
        raise InvoiceError("payment amount does not match invoice total")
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
                "amount_ghs": transaction.amount_ghs,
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


def as_invoice_public(invoice: InvoiceModel) -> InvoicePublicDict:
    return {
        "id": invoice.id,
        "tenant_id": invoice.tenant_id,
        "invoice_number": invoice.invoice_number,
        "period_start": invoice.period_start.isoformat(),
        "period_end": invoice.period_end.isoformat(),
        "currency": invoice.currency,
        "subtotal_ghs": invoice.subtotal_ghs,
        "tax_rate_bps": invoice.tax_rate_bps,
        "tax_label": invoice.tax_label,
        "tax_ghs": invoice.tax_ghs,
        "total_ghs": invoice.total_ghs,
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
        "unit_price_ghs": line.unit_price_ghs,
        "amount_ghs": line.amount_ghs,
        "metered_event_count": len(line.source_usage_event_ids or []),
        "created_at": line.created_at.isoformat(),
    }
