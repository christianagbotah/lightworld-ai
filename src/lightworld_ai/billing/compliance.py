"""Hubtel production contract verification (DIRECTIVE 009 Task 6).

Commercial readiness is a REVIEWED decision, never a configuration
accident:

  * :func:`record_hubtel_readiness` records the explicit commercial
    contract-verification review - the contract reference, the verified
    merchant/settlement accounts, the configured webhook secret, the
    reviewed rates and fees, the confirmed support and dispute contacts
    and the reviewed data-processing terms. Approval requires every
    checklist item to be explicitly True, a contract reference and a
    reviewer identity; anything else records a REFUSAL naming the gaps
    (fail-closed).
  * :func:`production_payments_allowed` is the gate the subscribe path
    consults in production: paid checkouts are refused until the LATEST
    readiness decision is an approval. A later refusal immediately
    re-closes production payments.
  * Every decision writes an immutable audit event; the review history
    is queryable for administration.

No paid activation is reachable in production until the review is
recorded AND approved, and even then only through the genuine
(non-sandbox) payment provider with its own credential gates.
"""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from lightworld_ai.models import AuditEventModel, HubtelReadinessModel

DECISION_APPROVED = "approved"
DECISION_REFUSED = "refused"
_VALID_DECISIONS = (DECISION_APPROVED, DECISION_REFUSED)


class ComplianceError(ValueError):
    """A commercial-readiness gate refused the operation (fail-closed)."""


class HubtelReadinessInput:
    """Validated checklist input for one readiness review."""

    def __init__(
        self,
        *,
        contract_reference: str,
        decision: str,
        merchant_account_verified: bool,
        settlement_account_verified: bool,
        webhook_secret_configured: bool,
        webhook_signature_verified: bool,
        rates_and_fees_reviewed: bool,
        support_and_dispute_contacts_confirmed: bool,
        data_processing_terms_reviewed: bool,
        notes: str = "",
    ) -> None:
        if decision not in _VALID_DECISIONS:
            raise ComplianceError(
                f"readiness decision must be one of {_VALID_DECISIONS}"
            )
        if not str(contract_reference).strip():
            raise ComplianceError(
                "the Hubtel contract reference is required (a commercial "
                "readiness review cannot cite no contract)"
            )
        self.contract_reference = str(contract_reference).strip()
        self.decision = decision
        self.merchant_account_verified = bool(merchant_account_verified)
        self.settlement_account_verified = bool(settlement_account_verified)
        self.webhook_secret_configured = bool(webhook_secret_configured)
        self.webhook_signature_verified = bool(webhook_signature_verified)
        self.rates_and_fees_reviewed = bool(rates_and_fees_reviewed)
        self.support_and_dispute_contacts_confirmed = bool(
            support_and_dispute_contacts_confirmed
        )
        self.data_processing_terms_reviewed = bool(data_processing_terms_reviewed)
        self.notes = str(notes).strip()

    def checklist(self) -> dict[str, bool]:
        return {
            "merchant_account_verified": self.merchant_account_verified,
            "settlement_account_verified": self.settlement_account_verified,
            "webhook_secret_configured": self.webhook_secret_configured,
            "webhook_signature_verified": self.webhook_signature_verified,
            "rates_and_fees_reviewed": self.rates_and_fees_reviewed,
            "support_and_dispute_contacts_confirmed": (
                self.support_and_dispute_contacts_confirmed
            ),
            "data_processing_terms_reviewed": self.data_processing_terms_reviewed,
        }

    def gaps(self) -> list[str]:
        return [name for name, ok in self.checklist().items() if not ok]


async def record_hubtel_readiness(
    session: AsyncSession,
    *,
    reviewed_by: str,
    payload: HubtelReadinessInput,
    audit: bool = True,
) -> HubtelReadinessModel:
    """Record one commercial-readiness review decision (fail-closed).

    An APPROVED decision requires every checklist item to be True; a
    request marked approved with gaps is converted to a REFUSAL naming
    the gaps (the review can never approve what was not verified).
    """
    if not str(reviewed_by).strip():
        raise ComplianceError(
            "a commercial-readiness review requires a reviewer identity"
        )
    decision = payload.decision
    gaps = payload.gaps()
    if decision == DECISION_APPROVED and gaps:
        decision = DECISION_REFUSED
        payload.notes = (
            payload.notes
            + ("; " if payload.notes else "")
            + "approval refused because the review is incomplete: "
            + ", ".join(gaps)
        ).strip()

    record = HubtelReadinessModel(
        contract_reference=payload.contract_reference,
        decision=decision,
        merchant_account_verified=payload.merchant_account_verified,
        settlement_account_verified=payload.settlement_account_verified,
        webhook_secret_configured=payload.webhook_secret_configured,
        webhook_signature_verified=payload.webhook_signature_verified,
        rates_and_fees_reviewed=payload.rates_and_fees_reviewed,
        support_and_dispute_contacts_confirmed=(
            payload.support_and_dispute_contacts_confirmed
        ),
        data_processing_terms_reviewed=payload.data_processing_terms_reviewed,
        reviewed_by=str(reviewed_by).strip(),
        notes=payload.notes[:1024],
    )
    session.add(record)
    if audit:
        session.add(
            AuditEventModel(
                actor=str(reviewed_by),
                action="billing.hubtel.readiness_reviewed",
                detail={
                    "contract_reference": payload.contract_reference,
                    "decision": decision,
                    "checklist": payload.checklist(),
                    "gaps": gaps,
                },
            )
        )
    await session.flush()
    return record


async def latest_hubtel_readiness(
    session: AsyncSession,
) -> HubtelReadinessModel | None:
    """The most recent readiness decision (or None)."""
    row = (
        (
            await session.execute(
                select(HubtelReadinessModel).order_by(
                    HubtelReadinessModel.id.desc()
                )
            )
        )
        .scalars()
        .first()
    )
    return row


async def production_payments_allowed(session: AsyncSession) -> bool:
    """The production paid-checkout gate.

    True only when the LATEST readiness decision is an approval (a later
    refusal re-closes payments immediately). With no review recorded the
    gate stays closed - production payments are never enabled by default.
    """
    latest = await latest_hubtel_readiness(session)
    return bool(latest is not None and latest.decision == DECISION_APPROVED)


async def readiness_state(session: AsyncSession) -> dict[str, object]:
    """The administrative view of the readiness gate."""
    latest = await latest_hubtel_readiness(session)
    if latest is None:
        return {
            "reviewed": False,
            "production_payments_allowed": False,
            "latest_decision": None,
            "reason": (
                "no Hubtel contract-verification review has been recorded; "
                "production paid checkouts remain closed"
            ),
        }
    return {
        "reviewed": True,
        "production_payments_allowed": latest.decision == DECISION_APPROVED,
        "latest_decision": latest.decision,
        "contract_reference": latest.contract_reference,
        "reviewed_by": latest.reviewed_by,
        "reviewed_at": latest.created_at.isoformat()
        if latest.created_at
        else "",
        "checklist": {
            "merchant_account_verified": latest.merchant_account_verified,
            "settlement_account_verified": latest.settlement_account_verified,
            "webhook_secret_configured": latest.webhook_secret_configured,
            "webhook_signature_verified": latest.webhook_signature_verified,
            "rates_and_fees_reviewed": latest.rates_and_fees_reviewed,
            "support_and_dispute_contacts_confirmed": (
                latest.support_and_dispute_contacts_confirmed
            ),
            "data_processing_terms_reviewed": latest.data_processing_terms_reviewed,
        },
        "notes": latest.notes or "",
    }


__all__ = [
    "ComplianceError",
    "HubtelReadinessInput",
    "latest_hubtel_readiness",
    "production_payments_allowed",
    "readiness_state",
    "record_hubtel_readiness",
]
