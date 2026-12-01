"""Commercial infrastructure routes (DIRECTIVE 010 Task 7).

Two surfaces under ``/api/v1/commercial``:

* Invoices - platform administrators generate (per tenant, explicit tax),
  issue, settle-gate to ``paid`` and void; tenant users can LIST and read
  ONLY their own tenant's invoices (cross-tenant reads are impossible by
  construction: the list query is tenant-scoped and record reads verify
  tenancy unless the caller is a platform admin).
* Controlled beta - admins mint/invite/revoke; users redeem (exact beta
  terms acceptance), check their own status and leave. Codes are never
  accepted from anonymous callers; every mutation is audited.
"""
from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from lightworld_ai.api.deps import (
    AuthContext,
    get_current_user,
    get_db,
    require_platform_admin,
)
from lightworld_ai.billing import beta_program, invoices, refunds
from lightworld_ai.models import InvoiceModel
from lightworld_ai.roles import is_platform_admin

router = APIRouter(prefix="/commercial", tags=["commercial"])


# ---------------------------------------------------------------- schemas
def _opt_str(value: object) -> str | None:
    """None-safe string coercion for optional response fields."""
    return None if value is None else str(value)


class InvoiceGenerate(BaseModel):
    tenant_id: str = Field(min_length=1, max_length=36)
    plan_code: str = Field(min_length=1, max_length=32)
    period_start: datetime
    period_end: datetime
    tax_rate_bps: int = Field(ge=0, le=3000, default=0)
    tax_label: str = Field(default="", max_length=64)
    notes: str = Field(default="", max_length=2000)


class InvoiceVoid(BaseModel):
    reason: str = Field(min_length=4, max_length=500)


class InvoiceMarkPaid(BaseModel):
    payment_transaction_id: str = Field(min_length=1, max_length=36)


class InvoicePublic(BaseModel):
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

    @classmethod
    def from_dict(cls, data: invoices.InvoicePublicDict) -> InvoicePublic:
        return cls(
            id=data["id"],
            tenant_id=data["tenant_id"],
            invoice_number=data["invoice_number"],
            period_start=data["period_start"],
            period_end=data["period_end"],
            currency=data["currency"],
            subtotal_ghs=data["subtotal_ghs"],
            tax_rate_bps=data["tax_rate_bps"],
            tax_label=data["tax_label"],
            tax_ghs=data["tax_ghs"],
            total_ghs=data["total_ghs"],
            status=data["status"],
            payment_transaction_id=data["payment_transaction_id"],
            notes=data["notes"],
            issued_at=data["issued_at"],
            paid_at=data["paid_at"],
            voided_at=data["voided_at"],
            void_reason=data["void_reason"],
            created_at=data["created_at"],
        )


class InvoiceLinePublic(BaseModel):
    id: str
    kind: str
    description: str
    quantity: int
    unit_price_ghs: float
    amount_ghs: float
    metered_event_count: int
    created_at: str

    @classmethod
    def from_dict(cls, data: invoices.InvoiceLinePublicDict) -> InvoiceLinePublic:
        return cls(
            id=data["id"],
            kind=data["kind"],
            description=data["description"],
            quantity=data["quantity"],
            unit_price_ghs=data["unit_price_ghs"],
            amount_ghs=data["amount_ghs"],
            metered_event_count=data["metered_event_count"],
            created_at=data["created_at"],
        )


class InviteCreate(BaseModel):
    cohort: str = Field(default="", max_length=64)
    max_redemptions: int = Field(ge=1, le=100000)
    expires_at: datetime | None = None
    notes: str = Field(default="", max_length=500)


class InvitePublic(BaseModel):
    id: str
    code: str
    cohort: str
    max_redemptions: int
    redeemed_count: int
    expires_at: str | None
    revoked_at: str | None
    notes: str
    created_by: str
    created_at: str

    @classmethod
    def from_dict(cls, data: beta_program.InvitePublicDict) -> InvitePublic:
        return cls(
            id=data["id"],
            code=data["code"],
            cohort=data["cohort"],
            max_redemptions=data["max_redemptions"],
            redeemed_count=data["redeemed_count"],
            expires_at=data["expires_at"],
            revoked_at=data["revoked_at"],
            notes=data["notes"],
            created_by=data["created_by"],
            created_at=data["created_at"],
        )


class RedeemInvite(BaseModel):
    code: str = Field(min_length=6, max_length=64)
    accept_terms_version: str = Field(min_length=1, max_length=64)


class ParticipationPublic(BaseModel):
    id: str
    user_id: str
    tenant_id: str
    cohort: str
    terms_version: str
    status: str
    consented_at: str
    left_at: str | None
    revoked_at: str | None = None

    @classmethod
    def from_dict(cls, data: beta_program.ParticipationPublicDict) -> ParticipationPublic:
        return cls(
            id=data["id"],
            user_id=data["user_id"],
            tenant_id=data["tenant_id"],
            cohort=data["cohort"],
            terms_version=data["terms_version"],
            status=data["status"],
            consented_at=data["consented_at"],
            left_at=data["left_at"],
            revoked_at=data.get("revoked_at"),
        )


def _map_service_errors(exc: ValueError) -> HTTPException:
    message = str(exc)
    code = status.HTTP_422_UNPROCESSABLE_ENTITY
    if "in production" in message:
        # Deployment-policy refusal: the environment, not the request
        # payload, is the reason (mirrors the 503 gates in routes_billing).
        return HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=message
        )
    if "not found" in message or "not recognized" in message:
        code = status.HTTP_404_NOT_FOUND
    elif any(
        phrase in message
        for phrase in (
            "already",
            "cap reached",
            "illegal transition",
            "different tenant",
            "double-charg",
            "not confirmed",
            "not bound",
            "duplicate subscription-period",
            "exceeds the refundable amount",
            "exceeds the outstanding amount",
            "expired",
            "revoked",
        )
    ):
        code = status.HTTP_409_CONFLICT
    return HTTPException(status_code=code, detail=message)


# --------------------------------------------------------------- invoices
@router.get("/invoices", response_model=list[InvoicePublic])
async def list_my_invoices(
    user: AuthContext = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> list[InvoicePublic]:
    """A tenant sees ONLY its own invoices (tenant-scoped by construction)."""
    rows = await invoices.tenant_invoices(session, user.tenant_id)
    return [InvoicePublic.from_dict(invoices.as_invoice_public(r)) for r in rows]


@router.get("/invoices/{invoice_id}", response_model=InvoicePublic)
async def read_invoice(
    invoice_id: str,
    user: AuthContext = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> InvoicePublic:
    invoice = await session.get(InvoiceModel, invoice_id)
    if invoice is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="invoice not found"
        )
    if invoice.tenant_id != user.tenant_id and not is_platform_admin(user.role):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="invoice not found",
        )
    return InvoicePublic.from_dict(invoices.as_invoice_public(invoice))


@router.post(
    "/invoices/generate",
    response_model=InvoicePublic,
    status_code=status.HTTP_201_CREATED,
)
async def generate_invoice(
    body: InvoiceGenerate,
    user: AuthContext = Depends(require_platform_admin),
    session: AsyncSession = Depends(get_db),
) -> InvoicePublic:
    try:
        invoice = await invoices.generate_invoice(
            session,
            tenant_id=body.tenant_id,
            period_start=body.period_start,
            period_end=body.period_end,
            plan_code=body.plan_code,
            tax_rate_bps=body.tax_rate_bps,
            tax_label=body.tax_label,
            actor=user.email,
            notes=body.notes,
        )
    except invoices.InvoiceError as exc:
        raise _map_service_errors(exc) from exc
    return InvoicePublic.from_dict(invoices.as_invoice_public(invoice))


@router.post("/invoices/{invoice_id}/issue", response_model=InvoicePublic)
async def issue_invoice(
    invoice_id: str,
    user: AuthContext = Depends(require_platform_admin),
    session: AsyncSession = Depends(get_db),
) -> InvoicePublic:
    try:
        invoice = await invoices.transition_invoice(
            session,
            invoice_id=invoice_id,
            to_status=invoices.STATUS_ISSUED,
            actor=user.email,
        )
    except invoices.InvoiceError as exc:
        raise _map_service_errors(exc) from exc
    return InvoicePublic.from_dict(invoices.as_invoice_public(invoice))


@router.post("/invoices/{invoice_id}/paid", response_model=InvoicePublic)
async def mark_invoice_paid(
    invoice_id: str,
    body: InvoiceMarkPaid,
    request: Request,
    user: AuthContext = Depends(require_platform_admin),
    session: AsyncSession = Depends(get_db),
) -> InvoicePublic:
    try:
        invoice = await invoices.mark_paid(
            session,
            invoice_id=invoice_id,
            payment_transaction_id=body.payment_transaction_id,
            actor=user.email,
            environment=request.app.state.settings.environment,
        )
    except invoices.InvoiceError as exc:
        raise _map_service_errors(exc) from exc
    return InvoicePublic.from_dict(invoices.as_invoice_public(invoice))


@router.post("/invoices/{invoice_id}/void", response_model=InvoicePublic)
async def void_invoice(
    invoice_id: str,
    body: InvoiceVoid,
    user: AuthContext = Depends(require_platform_admin),
    session: AsyncSession = Depends(get_db),
) -> InvoicePublic:
    try:
        invoice = await invoices.void_invoice(
            session,
            invoice_id=invoice_id,
            reason=body.reason,
            actor=user.email,
        )
    except invoices.InvoiceError as exc:
        raise _map_service_errors(exc) from exc
    return InvoicePublic.from_dict(invoices.as_invoice_public(invoice))


@router.get("/invoices/{invoice_id}/lines", response_model=list[InvoiceLinePublic])
async def read_invoice_lines(
    invoice_id: str,
    user: AuthContext = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> list[InvoiceLinePublic]:
    invoice = await session.get(InvoiceModel, invoice_id)
    if invoice is None or (
        invoice.tenant_id != user.tenant_id and not is_platform_admin(user.role)
    ):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="invoice not found"
        )
    rows = await invoices.invoice_lines(session, invoice_id)
    return [InvoiceLinePublic.from_dict(invoices.as_line_public(r)) for r in rows]


# ------------------------------------------------------------------- beta
@router.post(
    "/beta/invites",
    response_model=InvitePublic,
    status_code=status.HTTP_201_CREATED,
)
async def create_invite(
    body: InviteCreate,
    user: AuthContext = Depends(require_platform_admin),
    session: AsyncSession = Depends(get_db),
) -> InvitePublic:
    try:
        invite = await beta_program.create_invite(
            session,
            cohort=body.cohort,
            max_redemptions=body.max_redemptions,
            created_by=user.email,
            expires_at=body.expires_at,
            notes=body.notes,
        )
    except beta_program.BetaProgramError as exc:
        raise _map_service_errors(exc) from exc
    return InvitePublic.from_dict(beta_program.as_invite_public(invite))


@router.get("/beta/invites", response_model=list[InvitePublic])
async def list_invites(
    user: AuthContext = Depends(require_platform_admin),
    session: AsyncSession = Depends(get_db),
) -> list[InvitePublic]:
    rows = await beta_program.list_invites(session)
    return [InvitePublic.from_dict(beta_program.as_invite_public(r)) for r in rows]


@router.post("/beta/invites/{invite_id}/revoke", response_model=InvitePublic)
async def revoke_invite(
    invite_id: str,
    user: AuthContext = Depends(require_platform_admin),
    session: AsyncSession = Depends(get_db),
) -> InvitePublic:
    try:
        invite = await beta_program.revoke_invite(
            session, invite_id=invite_id, actor=user.email
        )
    except beta_program.BetaProgramError as exc:
        raise _map_service_errors(exc) from exc
    return InvitePublic.from_dict(beta_program.as_invite_public(invite))


@router.post(
    "/beta/redeem",
    response_model=ParticipationPublic,
    status_code=status.HTTP_201_CREATED,
)
async def redeem_invite(
    body: RedeemInvite,
    user: AuthContext = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> ParticipationPublic:
    try:
        participation = await beta_program.redeem_invite(
            session,
            user_id=user.user_id,
            tenant_id=user.tenant_id,
            actor_email=user.email,
            code=body.code,
            accept_terms_version=body.accept_terms_version,
        )
    except beta_program.BetaProgramError as exc:
        raise _map_service_errors(exc) from exc
    return ParticipationPublic.from_dict(
        beta_program.as_participation_public(participation)
    )


@router.get("/beta/status", response_model=ParticipationPublic | None)
async def beta_status(
    user: AuthContext = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> ParticipationPublic | None:
    row = await beta_program.participation_for_user(session, user.user_id)
    if row is None:
        return None
    return ParticipationPublic.from_dict(
        beta_program.as_participation_public(row)
    )


@router.post("/beta/leave", response_model=ParticipationPublic)
async def beta_leave(
    user: AuthContext = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> ParticipationPublic:
    try:
        row = await beta_program.leave_program(
            session,
            user_id=user.user_id,
            actor_email=user.email,
            tenant_id=user.tenant_id,
        )
    except beta_program.BetaProgramError as exc:
        raise _map_service_errors(exc) from exc
    return ParticipationPublic.from_dict(
        beta_program.as_participation_public(row)
    )


@router.get("/beta/participants", response_model=list[ParticipationPublic])
async def list_participants(
    user: AuthContext = Depends(require_platform_admin),
    session: AsyncSession = Depends(get_db),
) -> list[ParticipationPublic]:
    rows = await beta_program.list_participants(session)
    return [
        ParticipationPublic.from_dict(beta_program.as_participation_public(r))
        for r in rows
    ]


@router.post(
    "/beta/participants/{participation_id}/revoke",
    response_model=ParticipationPublic,
)
async def revoke_participation(
    participation_id: str,
    user: AuthContext = Depends(require_platform_admin),
    session: AsyncSession = Depends(get_db),
) -> ParticipationPublic:
    """DIRECTIVE 011 Task 5: revoke one participant's beta admission.

    From the moment this commits, the application-level beta access gate
    refuses the user (403, participation_state='revoked') - the gate is
    enforced for every authenticated request, not for forms.
    """
    try:
        participation = await beta_program.revoke_participation(
            session, participation_id=participation_id, actor=user.email
        )
    except beta_program.BetaProgramError as exc:
        raise _map_service_errors(exc) from exc
    return ParticipationPublic.from_dict(
        beta_program.as_participation_public(participation)
    )


# ------------------------------------------- refunds (DIRECTIVE 011 Task 1)
class RefundCreate(BaseModel):
    amount_ghs: float = Field(gt=0, le=1_000_000)
    reason: str = Field(min_length=4, max_length=500)


class RefundDecision(BaseModel):
    reason: str = Field(min_length=4, max_length=500)


class RefundPublic(BaseModel):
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

    @classmethod
    def from_dict(cls, data: refunds.RefundPublicDict) -> RefundPublic:
        return cls(
            id=data["id"],
            invoice_id=data["invoice_id"],
            tenant_id=data["tenant_id"],
            payment_transaction_id=data["payment_transaction_id"],
            amount_ghs=data["amount_ghs"],
            currency=data["currency"],
            reason=data["reason"],
            status=data["status"],
            processed_at=data["processed_at"],
            created_at=data["created_at"],
        )


@router.post(
    "/invoices/{invoice_id}/refunds",
    status_code=status.HTTP_201_CREATED,
    response_model=RefundPublic,
)
async def request_invoice_refund(
    invoice_id: str,
    body: RefundCreate,
    request: Request,
    user: AuthContext = Depends(require_platform_admin),
    session: AsyncSession = Depends(get_db),
) -> RefundPublic:
    """Open a capped, audited refund against a PAID invoice (fail-closed)."""
    try:
        refund = await refunds.request_refund(
            session,
            invoice_id=invoice_id,
            amount_ghs=body.amount_ghs,
            reason=body.reason,
            actor=user.email,
            environment=request.app.state.settings.environment,
        )
    except refunds.RefundError as exc:
        raise _map_service_errors(exc) from exc
    return RefundPublic.from_dict(refunds.as_refund_public(refund))


@router.get(
    "/invoices/{invoice_id}/refunds",
    response_model=list[RefundPublic],
)
async def list_invoice_refunds(
    invoice_id: str,
    user: AuthContext = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> list[RefundPublic]:
    """Refund ledger for one invoice (tenant-scoped; admins see all)."""
    invoice = await session.get(InvoiceModel, invoice_id)
    if invoice is None or (
        invoice.tenant_id != user.tenant_id and not is_platform_admin(user.role)
    ):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="invoice not found"
        )
    rows = await refunds.invoice_refunds(session, invoice_id)
    return [RefundPublic.from_dict(refunds.as_refund_public(r)) for r in rows]


@router.post("/refunds/{refund_id}/process", response_model=RefundPublic)
async def process_invoice_refund(
    refund_id: str,
    request: Request,
    user: AuthContext = Depends(require_platform_admin),
    session: AsyncSession = Depends(get_db),
) -> RefundPublic:
    """requested -> processed; caps re-verified under row locks."""
    try:
        refund = await refunds.process_refund(
            session,
            refund_id=refund_id,
            actor=user.email,
            environment=request.app.state.settings.environment,
        )
    except refunds.RefundError as exc:
        raise _map_service_errors(exc) from exc
    return RefundPublic.from_dict(refunds.as_refund_public(refund))


@router.post("/refunds/{refund_id}/reject", response_model=RefundPublic)
async def reject_invoice_refund(
    refund_id: str,
    body: RefundDecision,
    user: AuthContext = Depends(require_platform_admin),
    session: AsyncSession = Depends(get_db),
) -> RefundPublic:
    try:
        refund = await refunds.reject_refund(
            session, refund_id=refund_id, actor=user.email, reason=body.reason
        )
    except refunds.RefundError as exc:
        raise _map_service_errors(exc) from exc
    return RefundPublic.from_dict(refunds.as_refund_public(refund))


@router.post("/refunds/{refund_id}/cancel", response_model=RefundPublic)
async def cancel_invoice_refund(
    refund_id: str,
    body: RefundDecision,
    user: AuthContext = Depends(require_platform_admin),
    session: AsyncSession = Depends(get_db),
) -> RefundPublic:
    try:
        refund = await refunds.cancel_refund(
            session, refund_id=refund_id, actor=user.email, reason=body.reason
        )
    except refunds.RefundError as exc:
        raise _map_service_errors(exc) from exc
    return RefundPublic.from_dict(refunds.as_refund_public(refund))


# --------------------------------------- credit notes (DIRECTIVE 011 Task 1)
class CreditNoteCreate(BaseModel):
    tenant_id: str = Field(min_length=1, max_length=36)
    amount_ghs: float = Field(gt=0, le=1_000_000)
    reason: str = Field(min_length=4, max_length=500)


class CreditNoteApply(BaseModel):
    invoice_id: str = Field(min_length=1, max_length=36)


class CreditNotePublic(BaseModel):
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

    @classmethod
    def from_dict(cls, data: refunds.CreditNotePublicDict) -> CreditNotePublic:
        return cls(
            id=data["id"],
            tenant_id=data["tenant_id"],
            credit_number=data["credit_number"],
            amount_ghs=data["amount_ghs"],
            currency=data["currency"],
            reason=data["reason"],
            status=data["status"],
            applied_invoice_id=data["applied_invoice_id"],
            applied_at=data["applied_at"],
            voided_at=data["voided_at"],
            void_reason=data["void_reason"],
            created_at=data["created_at"],
        )


@router.post(
    "/credit-notes",
    status_code=status.HTTP_201_CREATED,
    response_model=CreditNotePublic,
)
async def issue_credit_note(
    body: CreditNoteCreate,
    user: AuthContext = Depends(require_platform_admin),
    session: AsyncSession = Depends(get_db),
) -> CreditNotePublic:
    """Mint an audited credit note (issued; applicable to one invoice)."""
    try:
        note = await refunds.issue_credit_note(
            session,
            tenant_id=body.tenant_id,
            amount_ghs=body.amount_ghs,
            reason=body.reason,
            actor=user.email,
        )
    except refunds.CreditNoteError as exc:
        raise _map_service_errors(exc) from exc
    return CreditNotePublic.from_dict(refunds.as_credit_note_public(note))


@router.get("/credit-notes", response_model=list[CreditNotePublic])
async def list_credit_notes(
    user: AuthContext = Depends(require_platform_admin),
    session: AsyncSession = Depends(get_db),
) -> list[CreditNotePublic]:
    rows = await refunds.tenant_credit_notes(session)
    return [CreditNotePublic.from_dict(refunds.as_credit_note_public(r)) for r in rows]


@router.post("/credit-notes/{note_id}/apply", response_model=CreditNotePublic)
async def apply_credit_note(
    note_id: str,
    body: CreditNoteApply,
    user: AuthContext = Depends(require_platform_admin),
    session: AsyncSession = Depends(get_db),
) -> CreditNotePublic:
    """Apply an issued credit note to one open invoice (fail-closed cap)."""
    try:
        note = await refunds.apply_credit_note(
            session,
            credit_note_id=note_id,
            invoice_id=body.invoice_id,
            actor=user.email,
        )
    except refunds.CreditNoteError as exc:
        raise _map_service_errors(exc) from exc
    return CreditNotePublic.from_dict(refunds.as_credit_note_public(note))


@router.post("/credit-notes/{note_id}/void", response_model=CreditNotePublic)
async def void_credit_note(
    note_id: str,
    body: RefundDecision,
    user: AuthContext = Depends(require_platform_admin),
    session: AsyncSession = Depends(get_db),
) -> CreditNotePublic:
    try:
        note = await refunds.void_credit_note(
            session, credit_note_id=note_id, actor=user.email, reason=body.reason
        )
    except refunds.CreditNoteError as exc:
        raise _map_service_errors(exc) from exc
    return CreditNotePublic.from_dict(refunds.as_credit_note_public(note))


@router.post(
    "/invoices/{invoice_id}/payment-intent",
    status_code=status.HTTP_201_CREATED,
)
async def create_invoice_payment_intent_route(
    invoice_id: str,
    request: Request,
    user: AuthContext = Depends(require_platform_admin),
    session: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    """Bind a payment intent to ONE issued invoice (DIRECTIVE 011).

    The intent amount is the invoice's EFFECTIVE total at binding time;
    ``mark_paid`` refuses any transaction bound to a different invoice.
    Production requires the recorded commercial-readiness approval and a
    real (non-sandbox) provider.
    """
    try:
        transaction = await invoices.create_invoice_payment_intent(
            session,
            invoice_id=invoice_id,
            actor=user.email,
            environment=request.app.state.settings.environment,
            payment_provider=request.app.state.payment_provider,
        )
    except invoices.InvoiceError as exc:
        raise _map_service_errors(exc) from exc
    return {
        "payment_transaction_id": transaction.id,
        "reference": transaction.reference,
        "amount_ghs": float(transaction.amount_ghs),
        "currency": transaction.currency,
        "bound_invoice_id": transaction.bound_invoice_id,
        "provider": transaction.provider,
        "status": transaction.status,
    }
