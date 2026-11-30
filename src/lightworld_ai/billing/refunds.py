"""Refunds and credit notes (DIRECTIVE 011 Task 1 - commercial integrity).

Money that has moved can be honestly returned or discounted, but only
through audited, capped, fail-closed ledgers:

Refunds (:class:`InvoiceRefundModel`, lifecycle
``requested -> processed | rejected | cancelled``):

  * only PAID invoices are refundable, and only out of the amount
    actually received (the settlement-verified effective total that
    ``mark_paid`` enforced);
  * cumulative PROCESSED refunds can never exceed that amount - partial
    refunds are allowed, over-refunding is impossible;
  * PRODUCTION refuses refunds whose source settlement arrived through
    the sandbox ledger or a sandbox provider: real money is never
    returned against a simulated settlement (the same honesty rule the
    settlement gate applies, mirrored for money leaving the platform).

Credit notes (:class:`CreditNoteModel`, lifecycle ``issued -> applied |
void``):

  * a credit note reduces ONE invoice's amount due; the settlement gate
    compares the bound payment intent against the EFFECTIVE total, so a
    discounted invoice can only be settled for its discounted amount;
  * applying more credit than the outstanding amount is refused; voiding
    releases the credit (a voided note can never be applied again);
  * credit numbers follow ``CN-YYYYMM-NNNNN`` (unique-constrained, same
    per-month discipline as ``INV-`` numbers).

Every mutation writes an immutable audit event.
"""
from __future__ import annotations

import uuid
from datetime import UTC, datetime
from decimal import Decimal
from typing import TypedDict

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from lightworld_ai.billing.invoices import (
    CHANNEL_SANDBOX_LEDGER,
    SANDBOX_PROVIDERS,
    STATUS_PAID,
    InvoiceError,
    _as_decimal,
    _get_invoice_or_raise,
    _money,
)
from lightworld_ai.models import (
    AuditEventModel,
    CreditNoteModel,
    InvoiceRefundModel,
    PaymentTransactionModel,
)

# Refund lifecycle statuses.
REFUND_REQUESTED = "requested"
REFUND_PROCESSED = "processed"
REFUND_REJECTED = "rejected"
REFUND_CANCELLED = "cancelled"

# Credit-note lifecycle statuses.
CREDIT_ISSUED = "issued"
CREDIT_APPLIED = "applied"
CREDIT_VOID = "void"

# A refund/credit-note reason is mandatory: money moves with a story.
_MIN_REASON = 4


class RefundError(InvoiceError):
    """A refund operation was refused (fail-closed)."""


class CreditNoteError(InvoiceError):
    """A credit-note operation was refused (fail-closed)."""


def _reason_or_raise(reason: str, kind: str) -> str:
    cleaned = reason.strip()
    if len(cleaned) < _MIN_REASON:
        raise InvoiceError(
            f"{kind} requires a reason of at least {_MIN_REASON} characters"
        )
    return cleaned[:500]


async def _next_credit_number(session: AsyncSession, when: datetime) -> str:
    """CN-YYYYMM-NNNNN: sequential per month, unique-constrained."""
    prefix = f"CN-{when.strftime('%Y%m')}-"
    rows = (
        (
            await session.execute(
                select(CreditNoteModel.credit_number).where(
                    CreditNoteModel.credit_number.like(f"{prefix}%")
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
            raise CreditNoteError(
                f"corrupt credit-note number sequence near {number}"
            ) from exc
    return f"{prefix}{sequence:05d}"


# ----------------------------------------------------------------- refunds
async def processed_refund_total(
    session: AsyncSession, invoice_id: str
) -> Decimal:
    """Refunds ENCUMBERING one invoice: requested + processed.

    Open refund requests count toward the cap just like processed ones -
    otherwise concurrent requests could jointly over-commit the amount
    actually received (money can only leave once)."""
    total = await session.execute(
        select(func.coalesce(func.sum(InvoiceRefundModel.amount_ghs), 0)).where(
            InvoiceRefundModel.invoice_id == invoice_id,
            InvoiceRefundModel.status.in_(
                (REFUND_REQUESTED, REFUND_PROCESSED)
            ),
        )
    )
    return _as_decimal(total.scalar_one())


async def request_refund(
    session: AsyncSession,
    *,
    invoice_id: str,
    amount_ghs: Decimal | float,
    reason: str,
    actor: str,
    environment: str = "dev",
) -> InvoiceRefundModel:
    """Open a refund request against a PAID invoice (fail-closed, audited).

    The request is a ledger record only - no money moves here. Processing
    (:func:`process_refund`) is the audited state change; PRODUCTION
    additionally refuses refunds of sandbox settlements at BOTH steps.
    """
    cleaned = _reason_or_raise(reason, "a refund request")
    amount = _money(_as_decimal(amount_ghs))
    if amount <= Decimal("0.00"):
        raise RefundError("refund amount must be positive")

    invoice = await _get_invoice_or_raise(session, invoice_id)
    if invoice.status != STATUS_PAID:
        raise RefundError(
            f"illegal transition: only paid invoices can be refunded; invoice "
            f"{invoice.invoice_number} is {invoice.status}"
        )
    transaction: PaymentTransactionModel | None = None
    if invoice.payment_transaction_id:
        transaction = await session.get(
            PaymentTransactionModel, invoice.payment_transaction_id
        )
    if transaction is None:
        raise RefundError(
            "refund refused: the invoice has no bound settlement "
            "transaction to refund against"
        )
    if environment == "production" and (
        transaction.settlement_channel == CHANNEL_SANDBOX_LEDGER
        or transaction.provider in SANDBOX_PROVIDERS
    ):
        raise RefundError(
            "sandbox settlements are refused in production: no real "
            "refund can be issued against a simulated settlement"
        )

    refunded = await processed_refund_total(session, invoice.id)
    received = _as_decimal(invoice.total_ghs)
    if refunded + amount > received:
        raise RefundError(
            "refund exceeds the refundable amount: requested "
            f"{amount} GHS, refundable {received - refunded} GHS "
            f"of {received} GHS received"
        )

    refund = InvoiceRefundModel(
        id=str(uuid.uuid4()),
        invoice_id=invoice.id,
        tenant_id=invoice.tenant_id,
        payment_transaction_id=transaction.id,
        amount_ghs=amount,
        currency=invoice.currency,
        reason=cleaned,
        status=REFUND_REQUESTED,
        settlement_evidence={},
    )
    session.add(refund)
    session.add(
        AuditEventModel(
            tenant_id=invoice.tenant_id,
            actor=actor,
            action="invoice.refund_requested",
            detail={
                "refund_id": refund.id,
                "invoice_id": invoice.id,
                "invoice_number": invoice.invoice_number,
                "payment_transaction_id": transaction.id,
                "amount_ghs": float(amount),
                "reason": cleaned,
                "environment": environment,
            },
        )
    )
    await session.commit()
    await session.refresh(refund)
    return refund


async def process_refund(
    session: AsyncSession,
    *,
    refund_id: str,
    actor: str,
    environment: str = "dev",
    evidence: dict | None = None,
) -> InvoiceRefundModel:
    """requested -> processed (audited; caps re-verified under row locks)."""
    refund = (
        await session.execute(
            select(InvoiceRefundModel)
            .where(InvoiceRefundModel.id == refund_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if refund is None:
        raise RefundError("refund not found")
    if refund.status != REFUND_REQUESTED:
        raise RefundError(
            f"illegal transition {refund.status} -> processed; only "
            "requested refunds can be processed"
        )
    invoice = await _get_invoice_or_raise(session, refund.invoice_id)
    if invoice.status != STATUS_PAID:
        raise RefundError("only paid invoices can be refunded")
    transaction: PaymentTransactionModel | None = None
    if refund.payment_transaction_id:
        transaction = await session.get(
            PaymentTransactionModel, refund.payment_transaction_id
        )
    if environment == "production" and (
        transaction is None
        or transaction.settlement_channel == CHANNEL_SANDBOX_LEDGER
        or transaction.provider in SANDBOX_PROVIDERS
    ):
        raise RefundError(
            "sandbox settlements are refused in production: no real "
            "refund can be issued against a simulated settlement"
        )
    refunded = await processed_refund_total(session, invoice.id)
    received = _as_decimal(invoice.total_ghs)
    amount = _as_decimal(refund.amount_ghs)
    if refunded + amount > received:
        raise RefundError(
            "refund exceeds the refundable amount: requested "
            f"{amount} GHS, refundable {received - refunded} GHS "
            f"of {received} GHS received"
        )

    refund.status = REFUND_PROCESSED
    refund.processed_at = datetime.now(UTC)
    refund.settlement_evidence = evidence or {"recorded": True, "environment": environment}
    session.add(
        AuditEventModel(
            tenant_id=refund.tenant_id,
            actor=actor,
            action="invoice.refund_processed",
            detail={
                "refund_id": refund.id,
                "invoice_id": invoice.id,
                "invoice_number": invoice.invoice_number,
                "amount_ghs": float(amount),
                "currency": refund.currency,
                "environment": environment,
            },
        )
    )
    await session.commit()
    await session.refresh(refund)
    return refund


async def reject_refund(
    session: AsyncSession, *, refund_id: str, actor: str, reason: str
) -> InvoiceRefundModel:
    """requested -> rejected with a mandatory reason (audited)."""
    cleaned = _reason_or_raise(reason, "a refund rejection")
    refund = (
        await session.execute(
            select(InvoiceRefundModel)
            .where(InvoiceRefundModel.id == refund_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if refund is None:
        raise RefundError("refund not found")
    if refund.status != REFUND_REQUESTED:
        raise RefundError(
            f"illegal transition {refund.status} -> rejected; only "
            "requested refunds can be rejected"
        )
    refund.status = REFUND_REJECTED
    session.add(
        AuditEventModel(
            tenant_id=refund.tenant_id,
            actor=actor,
            action="invoice.refund_rejected",
            detail={
                "refund_id": refund.id,
                "invoice_id": refund.invoice_id,
                "reason": cleaned,
            },
        )
    )
    await session.commit()
    await session.refresh(refund)
    return refund


async def cancel_refund(
    session: AsyncSession, *, refund_id: str, actor: str, reason: str
) -> InvoiceRefundModel:
    """requested -> cancelled (operator withdrew the request; audited)."""
    cleaned = _reason_or_raise(reason, "a refund cancellation")
    refund = (
        await session.execute(
            select(InvoiceRefundModel)
            .where(InvoiceRefundModel.id == refund_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if refund is None:
        raise RefundError("refund not found")
    if refund.status != REFUND_REQUESTED:
        raise RefundError(
            f"illegal transition {refund.status} -> cancelled; only "
            "requested refunds can be cancelled"
        )
    refund.status = REFUND_CANCELLED
    session.add(
        AuditEventModel(
            tenant_id=refund.tenant_id,
            actor=actor,
            action="invoice.refund_cancelled",
            detail={
                "refund_id": refund.id,
                "invoice_id": refund.invoice_id,
                "reason": cleaned,
            },
        )
    )
    await session.commit()
    await session.refresh(refund)
    return refund


async def invoice_refunds(
    session: AsyncSession, invoice_id: str
) -> list[InvoiceRefundModel]:
    rows = (
        (
            await session.execute(
                select(InvoiceRefundModel)
                .where(InvoiceRefundModel.invoice_id == invoice_id)
                .order_by(InvoiceRefundModel.created_at.asc())
            )
        )
        .scalars()
        .all()
    )
    return list(rows)


# ------------------------------------------------------------- credit notes
async def issue_credit_note(
    session: AsyncSession,
    *,
    tenant_id: str,
    amount_ghs: Decimal | float,
    reason: str,
    actor: str,
    currency: str = "GHS",
) -> CreditNoteModel:
    """Mint a credit note (issued; applyable later to one invoice)."""
    cleaned = _reason_or_raise(reason, "a credit note")
    amount = _money(_as_decimal(amount_ghs))
    if amount <= Decimal("0.00"):
        raise CreditNoteError("credit-note amount must be positive")
    now = datetime.now(UTC)
    note = CreditNoteModel(
        id=str(uuid.uuid4()),
        tenant_id=tenant_id,
        credit_number=await _next_credit_number(session, now),
        amount_ghs=amount,
        currency=currency,
        reason=cleaned,
        status=CREDIT_ISSUED,
    )
    session.add(note)
    session.add(
        AuditEventModel(
            tenant_id=tenant_id,
            actor=actor,
            action="credit_note.issued",
            detail={
                "credit_note_id": note.id,
                "credit_number": note.credit_number,
                "amount_ghs": float(amount),
                "currency": currency,
                "reason": cleaned,
            },
        )
    )
    await session.commit()
    await session.refresh(note)
    return note


async def apply_credit_note(
    session: AsyncSession,
    *,
    credit_note_id: str,
    invoice_id: str,
    actor: str,
) -> CreditNoteModel:
    """issued -> applied: reduce ONE invoice's amount due (fail-closed).

    The target invoice must still be open (draft or issued); a paid or
    voided invoice cannot be discounted retroactively. The note's amount
    must fit within the invoice's OUTSTANDING credit headroom (total
    minus already-applied credit); over-application is refused.
    """
    note = (
        await session.execute(
            select(CreditNoteModel)
            .where(CreditNoteModel.id == credit_note_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if note is None:
        raise CreditNoteError("credit note not found")
    if note.status != CREDIT_ISSUED:
        raise CreditNoteError(
            f"illegal transition {note.status} -> applied; only issued "
            "credit notes can be applied"
        )
    invoice = await _get_invoice_or_raise(session, invoice_id)
    if invoice.tenant_id != note.tenant_id:
        raise CreditNoteError("credit note belongs to a different tenant")
    if invoice.status not in ("draft", "issued"):
        raise CreditNoteError(
            f"credit notes apply to open invoices only; invoice "
            f"{invoice.invoice_number} is {invoice.status}"
        )
    applied = (
        await session.execute(
            select(func.coalesce(func.sum(CreditNoteModel.amount_ghs), 0)).where(
                CreditNoteModel.applied_invoice_id == invoice.id,
                CreditNoteModel.status == CREDIT_APPLIED,
            )
        )
    ).scalar_one()
    headroom = _as_decimal(invoice.total_ghs) - _as_decimal(applied)
    if _as_decimal(note.amount_ghs) > headroom:
        raise CreditNoteError(
            "credit note exceeds the outstanding amount: credit "
            f"{_as_decimal(note.amount_ghs)} GHS, headroom {headroom} GHS"
        )
    if note.currency != invoice.currency:
        raise CreditNoteError("credit-note currency does not match the invoice currency")

    note.status = CREDIT_APPLIED
    note.applied_invoice_id = invoice.id
    note.applied_at = datetime.now(UTC)
    session.add(
        AuditEventModel(
            tenant_id=note.tenant_id,
            actor=actor,
            action="credit_note.applied",
            detail={
                "credit_note_id": note.id,
                "credit_number": note.credit_number,
                "invoice_id": invoice.id,
                "invoice_number": invoice.invoice_number,
                "amount_ghs": float(_as_decimal(note.amount_ghs)),
            },
        )
    )
    await session.commit()
    await session.refresh(note)
    return note


async def void_credit_note(
    session: AsyncSession,
    *,
    credit_note_id: str,
    actor: str,
    reason: str,
) -> CreditNoteModel:
    """issued -> void with a mandatory reason (audited)."""
    cleaned = _reason_or_raise(reason, "a credit-note void")
    note = (
        await session.execute(
            select(CreditNoteModel)
            .where(CreditNoteModel.id == credit_note_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if note is None:
        raise CreditNoteError("credit note not found")
    if note.status != CREDIT_ISSUED:
        raise CreditNoteError(
            f"illegal transition {note.status} -> void; only issued "
            "credit notes can be voided (an applied credit is part of "
            "the settlement record)"
        )
    note.status = CREDIT_VOID
    note.voided_at = datetime.now(UTC)
    note.void_reason = cleaned
    session.add(
        AuditEventModel(
            tenant_id=note.tenant_id,
            actor=actor,
            action="credit_note.voided",
            detail={
                "credit_note_id": note.id,
                "credit_number": note.credit_number,
                "reason": cleaned,
            },
        )
    )
    await session.commit()
    await session.refresh(note)
    return note


async def tenant_credit_notes(
    session: AsyncSession, tenant_id: str | None = None
) -> list[CreditNoteModel]:
    query = select(CreditNoteModel).order_by(CreditNoteModel.created_at.desc())
    if tenant_id is not None:
        query = query.where(CreditNoteModel.tenant_id == tenant_id)
    rows = ((await session.execute(query)).scalars().all())
    return list(rows)


# ------------------------------------------------------------ public views
class RefundPublicDict(TypedDict):
    """Typed response contract for one refund."""

    id: str
    invoice_id: str
    tenant_id: str
    payment_transaction_id: str | None
    amount_ghs: float
    currency: str
    reason: str
    status: str
    processed_at: str | None
    created_at: str


class CreditNotePublicDict(TypedDict):
    """Typed response contract for one credit note."""

    id: str
    tenant_id: str
    credit_number: str
    amount_ghs: float
    currency: str
    reason: str
    status: str
    applied_invoice_id: str | None
    applied_at: str | None
    voided_at: str | None
    void_reason: str
    created_at: str


def as_refund_public(refund: InvoiceRefundModel) -> RefundPublicDict:
    return {
        "id": refund.id,
        "invoice_id": refund.invoice_id,
        "tenant_id": refund.tenant_id,
        "payment_transaction_id": refund.payment_transaction_id,
        "amount_ghs": float(refund.amount_ghs),
        "currency": refund.currency,
        "reason": refund.reason,
        "status": refund.status,
        "processed_at": refund.processed_at.isoformat()
        if refund.processed_at
        else None,
        "created_at": refund.created_at.isoformat(),
    }


def as_credit_note_public(note: CreditNoteModel) -> CreditNotePublicDict:
    return {
        "id": note.id,
        "tenant_id": note.tenant_id,
        "credit_number": note.credit_number,
        "amount_ghs": float(note.amount_ghs),
        "currency": note.currency,
        "reason": note.reason,
        "status": note.status,
        "applied_invoice_id": note.applied_invoice_id,
        "applied_at": note.applied_at.isoformat() if note.applied_at else None,
        "voided_at": note.voided_at.isoformat() if note.voided_at else None,
        "void_reason": note.void_reason,
        "created_at": note.created_at.isoformat(),
    }
