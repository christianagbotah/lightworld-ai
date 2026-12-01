"""DIRECTIVE 010 Task 7: commercial infrastructure journey.

Contract under test:

* Invoice engine: generation aggregates plan + metered usage into lines
  with Decimal-exact totals; ``INV-YYYYMM-NNNNN`` numbering; explicit
  tax (non-zero without a label is refused); one path to ``paid`` (the
  settlement gate - unverified settlement can never mark an invoice
  paid); no double-charging of one payment transaction across invoices;
  no re-billing of usage events already attached to a non-void invoice;
  voiding releases events; illegal transitions refused; tenant
  isolation on reads; platform-admin-only mutations; audited.
* Controlled beta: invite minting is platform-admin only; redemption
  requires EXACT acceptance of the current pinned terms version (a
  mismatch is refused, never silently upgraded); caps, expiry and
  revocation are enforced at redeem time; one participation per user;
  leaving is recorded; participants are audited WITHOUT the code value.
* Terms consistency: docs/BETA_TERMS.md carries the pinned version.
"""
from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from tests.conftest import make_app_session, provision_platform_admin

from lightworld_ai.billing import beta_program
from lightworld_ai.billing.invoices import InvoiceError, transition_invoice
from lightworld_ai.models import (
    AuditEventModel,
    InvoiceModel,
    PaymentTransactionModel,
    UsageEventModel,
    UserModel,
)

PERIOD_START = datetime.now(UTC) - timedelta(hours=2)
PERIOD_END = datetime.now(UTC) + timedelta(hours=1)


def _iso(dt: datetime) -> str:
    return dt.isoformat()


async def _tenant_and_user(session, email: str) -> tuple[str, str]:
    row = (
        await session.execute(select(UserModel).where(UserModel.email == email))
    ).scalar_one()
    return row.tenant_id, row.id


def _generate_body(tenant_id: str, **overrides: object) -> dict[str, object]:
    body: dict[str, object] = {
        "tenant_id": tenant_id,
        "plan_code": "business",
        "period_start": _iso(PERIOD_START),
        "period_end": _iso(PERIOD_END),
        "tax_rate_bps": 0,
        "tax_label": "",
        "notes": "beta period invoice",
    }
    body.update(overrides)
    return body


async def _seed_usage(session, tenant_id: str, user_id: str, count: int) -> None:
    for _ in range(count):
        session.add(
            UsageEventModel(tenant_id=tenant_id, user_id=user_id, kind="chat_message")
        )
    await session.commit()


async def _settled_transaction(
    session, tenant_id: str, amount: float = 199.0,
    bound_invoice_id: str | None = None,
) -> str:
    """A settlement-verified transaction; D011 binds it to ONE invoice."""
    transaction = PaymentTransactionModel(
        id=str(uuid.uuid4()),
        tenant_id=tenant_id,
        plan_code="business",
        provider="offline-sandbox",
        reference=f"sbx-{uuid.uuid4().hex[:12]}",
        amount_ghs=amount,
        currency="GHS",
        status="confirmed",
        settlement_verified=True,
        settlement_channel="sandbox-ledger",
        settlement_evidence={"verified": True},
        status_history=[{"from": "pending", "to": "confirmed"}],
        bound_invoice_id=bound_invoice_id,
    )
    session.add(transaction)
    await session.commit()
    return transaction.id


def _metered_lines(lines: list[dict[str, object]]) -> list[dict[str, object]]:
    return [line for line in lines if line["kind"] == "metered"]


async def _invoice_lines(
    client: AsyncClient, invoice_id: str, admin_headers: dict[str, str]
) -> list[dict[str, object]]:
    response = await client.get(
        f"/api/v1/commercial/invoices/{invoice_id}/lines",
        headers=admin_headers,
    )
    assert response.status_code == 200
    return response.json()  # type: ignore[no-any-return]


# ------------------------------------------------------------ invoice engine
async def test_invoice_lifecycle_is_settlement_gated() -> None:
    """draft -> issued -> paid requires verified settlement; refusals hold."""
    async with make_app_session() as (app, session):
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://t") as client:
            await client.post(
                "/api/v1/auth/register",
                json={
                    "email": "inv-cust@example.com",
                    "password": "Password123!",
                    "display_name": "Invoice Customer",
                },
            )
            admin_headers = await provision_platform_admin(
                app, client, "inv-admin@example.com"
            )
            tenant_id, user_id = await _tenant_and_user(
                session, "inv-cust@example.com"
            )
            await _seed_usage(session, tenant_id, user_id, 7)

            login = await client.post(
                "/api/v1/auth/login",
                json={"email": "inv-cust@example.com", "password": "Password123!"},
            )
            user_headers = {
                "Authorization": f"Bearer {login.json()['access_token']}"
            }

            # platform-admin-only mutation: ordinary members are refused
            refused = await client.post(
                "/api/v1/commercial/invoices/generate",
                json=_generate_body(tenant_id),
                headers=user_headers,
            )
            assert refused.status_code == 403

            created = await client.post(
                "/api/v1/commercial/invoices/generate",
                json=_generate_body(tenant_id),
                headers=admin_headers,
            )
            assert created.status_code == 201, created.text
            invoice = created.json()
            assert invoice["invoice_number"].startswith("INV-")
            assert invoice["invoice_number"].endswith("-00001")
            assert invoice["status"] == "draft"
            assert invoice["subtotal_ghs"] == 199.0
            assert invoice["total_ghs"] == 199.0

            lines = await _invoice_lines(client, invoice["id"], admin_headers)
            assert {line["kind"] for line in lines} == {"subscription", "metered"}
            metered = _metered_lines(lines)[0]
            assert metered["quantity"] == 7
            assert metered["unit_price_ghs"] == 0.0
            assert metered["amount_ghs"] == 0.0

            # unverified settlement can NEVER mark an invoice paid
            missing_txn = await client.post(
                f"/api/v1/commercial/invoices/{invoice['id']}/paid",
                json={"payment_transaction_id": str(uuid.uuid4())},
                headers=admin_headers,
            )
            assert missing_txn.status_code == 404

            transaction_id = await _settled_transaction(
                session, tenant_id, bound_invoice_id=invoice["id"]
            )
            row = await session.get(PaymentTransactionModel, transaction_id)
            row.status = "pending"
            row.settlement_verified = False
            await session.commit()
            not_settled = await client.post(
                f"/api/v1/commercial/invoices/{invoice['id']}/paid",
                json={"payment_transaction_id": transaction_id},
                headers=admin_headers,
            )
            assert not_settled.status_code == 409, not_settled.text

            row.status = "confirmed"
            row.settlement_verified = False
            await session.commit()
            unconfirmed = await client.post(
                f"/api/v1/commercial/invoices/{invoice['id']}/paid",
                json={"payment_transaction_id": transaction_id},
                headers=admin_headers,
            )
            assert unconfirmed.status_code == 409

            valid_before_issue = await _settled_transaction(
                session, tenant_id, bound_invoice_id=invoice["id"]
            )
            draft_payment = await client.post(
                f"/api/v1/commercial/invoices/{invoice['id']}/paid",
                json={"payment_transaction_id": valid_before_issue},
                headers=admin_headers,
            )
            assert draft_payment.status_code == 409

            issued = await client.post(
                f"/api/v1/commercial/invoices/{invoice['id']}/issue",
                headers=admin_headers,
            )
            assert issued.status_code == 200
            assert issued.json()["status"] == "issued"
            assert issued.json()["issued_at"] is not None

            wrong_amount = await _settled_transaction(
                session, tenant_id, amount=0.01, bound_invoice_id=invoice["id"]
            )
            underpaid = await client.post(
                f"/api/v1/commercial/invoices/{invoice['id']}/paid",
                json={"payment_transaction_id": wrong_amount},
                headers=admin_headers,
            )
            assert underpaid.status_code == 422
            assert "amount does not match" in underpaid.json()["detail"]
            wrong_currency = await _settled_transaction(
                session, tenant_id, bound_invoice_id=invoice["id"]
            )
            wrong_row = await session.get(PaymentTransactionModel, wrong_currency)
            wrong_row.currency = "USD"
            await session.commit()
            refused_currency = await client.post(
                f"/api/v1/commercial/invoices/{invoice['id']}/paid",
                json={"payment_transaction_id": wrong_currency},
                headers=admin_headers,
            )
            assert refused_currency.status_code == 422
            assert "currency does not match" in refused_currency.json()["detail"]

            settled_txn = await _settled_transaction(
                session, tenant_id, bound_invoice_id=invoice["id"]
            )
            paid = await client.post(
                f"/api/v1/commercial/invoices/{invoice['id']}/paid",
                json={"payment_transaction_id": settled_txn},
                headers=admin_headers,
            )
            assert paid.status_code == 200, paid.text
            assert paid.json()["status"] == "paid"
            assert paid.json()["paid_at"] is not None

            another_txn = await _settled_transaction(
                session, tenant_id, bound_invoice_id=invoice["id"]
            )
            rebound = await client.post(
                f"/api/v1/commercial/invoices/{invoice['id']}/paid",
                json={"payment_transaction_id": another_txn},
                headers=admin_headers,
            )
            assert rebound.status_code == 409

            # no double-charging: the SAME transaction cannot settle twice.
            # DIRECTIVE 011 tightens the gate: a payment intent is BOUND to
            # one invoice, so offering it to a second invoice is refused on
            # the binding check (the ledger-clash defense stays behind it,
            # exercised by the D011 unit tests).
            second = await client.post(
                "/api/v1/commercial/invoices/generate",
                json=_generate_body(
                    tenant_id,
                    period_start=_iso(PERIOD_END),
                    period_end=_iso(PERIOD_END + timedelta(hours=2)),
                ),
                headers=admin_headers,
            )
            assert second.status_code == 201
            second_issue = await client.post(
                f"/api/v1/commercial/invoices/{second.json()['id']}/issue",
                headers=admin_headers,
            )
            assert second_issue.status_code == 200
            double = await client.post(
                f"/api/v1/commercial/invoices/{second.json()['id']}/paid",
                json={"payment_transaction_id": settled_txn},
                headers=admin_headers,
            )
            assert double.status_code == 409
            assert "not bound" in double.json()["detail"]

            # paid is terminal: no further transitions
            terminal = await client.post(
                f"/api/v1/commercial/invoices/{invoice['id']}/void",
                json={"reason": "trying to void a paid invoice"},
                headers=admin_headers,
            )
            assert terminal.status_code == 409

            # the tenant sees its own invoices; settlement is audited
            visible = await client.get(
                "/api/v1/commercial/invoices", headers=user_headers
            )
            assert visible.status_code == 200
            assert len(visible.json()) == 2
            audits = (
                (
                    await session.execute(
                        select(AuditEventModel).where(
                            AuditEventModel.action == "invoice.paid"
                        )
                    )
                )
                .scalars()
                .all()
            )
            assert any(
                audit.detail.get("settlement_channel") == "sandbox-ledger"
                for audit in audits
            )


async def test_invoice_no_double_billing_and_void_release() -> None:
    """Usage events bill once; void releases them for a corrected re-issue."""
    async with make_app_session() as (app, session):
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://t") as client:
            await client.post(
                "/api/v1/auth/register",
                json={
                    "email": "dbl@example.com",
                    "password": "Password123!",
                    "display_name": "Double Billing",
                },
            )
            admin_headers = await provision_platform_admin(
                app, client, "dbl-admin@example.com"
            )
            tenant_id, user_id = await _tenant_and_user(session, "dbl@example.com")
            await _seed_usage(session, tenant_id, user_id, 5)

            body = _generate_body(tenant_id, plan_code="free")
            first = await client.post(
                "/api/v1/commercial/invoices/generate",
                json=body,
                headers=admin_headers,
            )
            assert first.status_code == 201
            first_metered = _metered_lines(
                await _invoice_lines(client, first.json()["id"], admin_headers)
            )
            assert len(first_metered) == 1
            assert first_metered[0]["quantity"] == 5

            # DIRECTIVE 011: a duplicate subscription-period invoice is
            # IMPOSSIBLE - regenerating for the same period while the first
            # draft is live is refused (previously it produced a
            # subscription-only duplicate worksheet)
            second = await client.post(
                "/api/v1/commercial/invoices/generate",
                json=body,
                headers=admin_headers,
            )
            assert second.status_code == 409
            assert "duplicate subscription-period" in second.json()["detail"]

            # voiding the first invoice RELEASES its events
            voided = await client.post(
                f"/api/v1/commercial/invoices/{first.json()['id']}/void",
                json={"reason": "wrong period; re-issue with correct tax"},
                headers=admin_headers,
            )
            assert voided.status_code == 200
            assert voided.json()["status"] == "void"
            assert voided.json()["void_reason"].startswith("wrong period")

            third = await client.post(
                "/api/v1/commercial/invoices/generate",
                json=body,
                headers=admin_headers,
            )
            assert third.status_code == 201
            third_metered = _metered_lines(
                await _invoice_lines(client, third.json()["id"], admin_headers)
            )
            assert len(third_metered) == 1
            assert third_metered[0]["quantity"] == 5


async def test_invoice_tax_is_explicit_and_validated() -> None:
    """Non-zero tax without a label is refused; labelled tax is computed."""
    async with make_app_session() as (app, session):
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://t") as client:
            await client.post(
                "/api/v1/auth/register",
                json={
                    "email": "tax@example.com",
                    "password": "Password123!",
                    "display_name": "Tax Check",
                },
            )
            admin_headers = await provision_platform_admin(
                app, client, "tax-admin@example.com"
            )
            tenant_id, _user_id = await _tenant_and_user(session, "tax@example.com")

            # a non-zero rate without a recorded label is refused (422)
            unlabelled = await client.post(
                "/api/v1/commercial/invoices/generate",
                json=_generate_body(tenant_id, tax_rate_bps=150),
                headers=admin_headers,
            )
            assert unlabelled.status_code == 422
            assert "tax_label" in unlabelled.json()["detail"]

            # out-of-bound rates are rejected by schema validation
            out_of_bound = await client.post(
                "/api/v1/commercial/invoices/generate",
                json=_generate_body(tenant_id, tax_rate_bps=5000, tax_label="x"),
                headers=admin_headers,
            )
            assert out_of_bound.status_code == 422

            # a labelled 1.50% rate computes half-up on Decimal math:
            # 199.00 * 0.0150 = 2.985 -> 2.99; total 201.99
            labelled = await client.post(
                "/api/v1/commercial/invoices/generate",
                json=_generate_body(
                    tenant_id,
                    tax_rate_bps=150,
                    tax_label="reviewed beta finance decision",
                ),
                headers=admin_headers,
            )
            assert labelled.status_code == 201, labelled.text
            assert labelled.json()["tax_rate_bps"] == 150
            assert labelled.json()["tax_ghs"] == 2.99
            assert labelled.json()["total_ghs"] == 201.99


async def test_invoice_cross_tenant_read_is_refused() -> None:
    """A tenant cannot read another tenant's invoice (404, not 403)."""
    async with make_app_session() as (app, session):
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://t") as client:
            for email in ("iso-a@example.com", "iso-b@example.com"):
                await client.post(
                    "/api/v1/auth/register",
                    json={
                        "email": email,
                        "password": "Password123!",
                        "display_name": email,
                    },
                )
            admin_headers = await provision_platform_admin(
                app, client, "iso-admin@example.com"
            )
            tenant_a, _ = await _tenant_and_user(session, "iso-a@example.com")
            created = await client.post(
                "/api/v1/commercial/invoices/generate",
                json=_generate_body(tenant_a),
                headers=admin_headers,
            )
            assert created.status_code == 201
            invoice_id = created.json()["id"]

            login_b = await client.post(
                "/api/v1/auth/login",
                json={"email": "iso-b@example.com", "password": "Password123!"},
            )
            headers_b = {
                "Authorization": f"Bearer {login_b.json()['access_token']}"
            }
            cross = await client.get(
                f"/api/v1/commercial/invoices/{invoice_id}", headers=headers_b
            )
            assert cross.status_code == 404
            cross_lines = await client.get(
                f"/api/v1/commercial/invoices/{invoice_id}/lines",
                headers=headers_b,
            )
            assert cross_lines.status_code == 404
            own_list = await client.get(
                "/api/v1/commercial/invoices", headers=headers_b
            )
            assert own_list.status_code == 200
            assert own_list.json() == []


async def test_invoice_number_sequence_is_per_month() -> None:
    """Same-month sequence increments; the next billing month resets it."""
    # Fixed UTC billing periods: never depend on the wall clock near midnight
    # or month/year boundaries. Include an explicit December-to-January rollover.
    start = datetime(2026, 12, 31, 20, tzinfo=UTC)
    boundary = datetime(2026, 12, 31, 22, tzinfo=UTC)
    next_month = datetime(2027, 1, 1, tzinfo=UTC)
    async with make_app_session() as (app, session):
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://t") as client:
            await client.post(
                "/api/v1/auth/register",
                json={
                    "email": "seq@example.com",
                    "password": "Password123!",
                    "display_name": "Sequence",
                },
            )
            admin_headers = await provision_platform_admin(
                app, client, "seq-admin@example.com"
            )
            tenant_id, _ = await _tenant_and_user(session, "seq@example.com")
            first = await client.post(
                "/api/v1/commercial/invoices/generate",
                json=_generate_body(
                    tenant_id, plan_code="pro",
                    period_start=_iso(start), period_end=_iso(boundary),
                ),
                headers=admin_headers,
            )
            # boundary-touching periods are legal (half-open ranges) and
            # keep the same-month numbering sequence
            second = await client.post(
                "/api/v1/commercial/invoices/generate",
                json=_generate_body(
                    tenant_id,
                    plan_code="pro",
                    period_start=_iso(boundary),
                    period_end=_iso(next_month),
                ),
                headers=admin_headers,
            )
            third = await client.post(
                "/api/v1/commercial/invoices/generate",
                json=_generate_body(
                    tenant_id,
                    plan_code="pro",
                    period_start=_iso(next_month),
                    period_end=_iso(next_month + timedelta(hours=2)),
                ),
                headers=admin_headers,
            )
            assert first.status_code == 201, first.text
            assert second.status_code == 201, second.text
            assert third.status_code == 201, third.text
            assert first.json()["invoice_number"] == "INV-202612-00001"
            assert second.json()["invoice_number"] == "INV-202612-00002"
            assert third.json()["invoice_number"] == "INV-202701-00001"
            assert first.json()["subtotal_ghs"] == 49.0


async def test_generic_transition_path_refuses_paid() -> None:
    """The ONE path to ``paid`` is mark_paid: the generic path refuses."""
    async with make_app_session() as (app, session):
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://t") as client:
            await client.post(
                "/api/v1/auth/register",
                json={
                    "email": "path@example.com",
                    "password": "Password123!",
                    "display_name": "Path Guard",
                },
            )
            admin_headers = await provision_platform_admin(
                app, client, "path-admin@example.com"
            )
            tenant_id, _ = await _tenant_and_user(session, "path@example.com")
            created = await client.post(
                "/api/v1/commercial/invoices/generate",
                json=_generate_body(tenant_id),
                headers=admin_headers,
            )
            invoice_id = created.json()["id"]
            await session.commit()

            invoice = await session.get(InvoiceModel, invoice_id)
            assert invoice is not None
            # the generic path refuses paid REGARDLESS of current status
            with pytest.raises(InvoiceError, match="settlement-gated"):
                await transition_invoice(
                    session,
                    invoice_id=invoice.id,
                    to_status="paid",
                    actor="attacker@example.com",
                )
            invoice.status = "issued"
            await session.commit()
            with pytest.raises(InvoiceError, match="mark_paid"):
                await transition_invoice(
                    session,
                    invoice_id=invoice.id,
                    to_status="paid",
                    actor="attacker@example.com",
                )


# ------------------------------------------------------------- beta program
async def test_beta_redemption_consent_and_caps(
    app, client, platform_admin_headers  # type: ignore[no-untyped-def]
) -> None:
    emails = ("beta-a@example.com", "beta-b@example.com", "beta-c@example.com")
    headers: dict[str, dict[str, str]] = {}
    for email in emails:
        await client.post(
            "/api/v1/auth/register",
            json={"email": email, "password": "Password123!", "display_name": email},
        )
        login = await client.post(
            "/api/v1/auth/login", json={"email": email, "password": "Password123!"}
        )
        headers[email] = {"Authorization": f"Bearer {login.json()['access_token']}"}

    # minting is platform-admin only
    anonymous = await client.post(
        "/api/v1/commercial/beta/invites",
        json={"cohort": "accra-01", "max_redemptions": 2},
    )
    assert anonymous.status_code == 401
    forbidden = await client.post(
        "/api/v1/commercial/beta/invites",
        json={"cohort": "accra-01", "max_redemptions": 2},
        headers=headers["beta-a@example.com"],
    )
    assert forbidden.status_code == 403

    created = await client.post(
        "/api/v1/commercial/beta/invites",
        json={
            "cohort": "accra-01",
            "max_redemptions": 2,
            "notes": "first controlled cohort",
        },
        headers=platform_admin_headers,
    )
    assert created.status_code == 201, created.text
    invite = created.json()
    assert invite["code"].startswith("BETA-")
    assert invite["redeemed_count"] == 0

    # consent mismatch: out-of-date terms acceptance is REFUSED, and the
    # refusal names the required version (fail-closed, no silent upgrade)
    stale = await client.post(
        "/api/v1/commercial/beta/redeem",
        json={
            "code": invite["code"],
            "accept_terms_version": "beta-terms-2020-v1",
        },
        headers=headers["beta-a@example.com"],
    )
    assert stale.status_code == 422
    assert beta_program.BETA_TERMS_VERSION in stale.json()["detail"]

    # correct consent -> participation with the pinned version
    redeemed = await client.post(
        "/api/v1/commercial/beta/redeem",
        json={
            "code": invite["code"],
            "accept_terms_version": beta_program.BETA_TERMS_VERSION,
        },
        headers=headers["beta-a@example.com"],
    )
    assert redeemed.status_code == 201, redeemed.text
    assert redeemed.json()["cohort"] == "accra-01"
    assert redeemed.json()["terms_version"] == beta_program.BETA_TERMS_VERSION
    assert redeemed.json()["status"] == "active"

    # unknown code -> 404; re-redeem -> 409 (already participating)
    unknown = await client.post(
        "/api/v1/commercial/beta/redeem",
        json={
            "code": "BETA-" + "0" * 16,
            "accept_terms_version": beta_program.BETA_TERMS_VERSION,
        },
        headers=headers["beta-b@example.com"],
    )
    assert unknown.status_code == 404
    again = await client.post(
        "/api/v1/commercial/beta/redeem",
        json={
            "code": invite["code"],
            "accept_terms_version": beta_program.BETA_TERMS_VERSION,
        },
        headers=headers["beta-a@example.com"],
    )
    assert again.status_code == 409

    # cap = 2: second user OK, third user refused
    second = await client.post(
        "/api/v1/commercial/beta/redeem",
        json={
            "code": invite["code"],
            "accept_terms_version": beta_program.BETA_TERMS_VERSION,
        },
        headers=headers["beta-b@example.com"],
    )
    assert second.status_code == 201
    cap = await client.post(
        "/api/v1/commercial/beta/redeem",
        json={
            "code": invite["code"],
            "accept_terms_version": beta_program.BETA_TERMS_VERSION,
        },
        headers=headers["beta-c@example.com"],
    )
    assert cap.status_code == 409
    assert "cap" in cap.json()["detail"]

    # status: participant sees their own; non-participant sees None
    status_a = await client.get(
        "/api/v1/commercial/beta/status", headers=headers["beta-a@example.com"]
    )
    assert status_a.status_code == 200
    assert status_a.json()["status"] == "active"
    status_c = await client.get(
        "/api/v1/commercial/beta/status", headers=headers["beta-c@example.com"]
    )
    assert status_c.status_code == 200
    assert status_c.json() is None

    # leaving is recorded, never erased
    left = await client.post(
        "/api/v1/commercial/beta/leave", headers=headers["beta-b@example.com"]
    )
    assert left.status_code == 200
    assert left.json()["status"] == "left"
    assert left.json()["left_at"] is not None

    # admin participant view sees all, including the left record
    participants = await client.get(
        "/api/v1/commercial/beta/participants", headers=platform_admin_headers
    )
    assert participants.status_code == 200
    assert {row["status"] for row in participants.json()} == {"active", "left"}

    # audit trail references the invite ID, NEVER the code value
    factory = app.state.session_factory
    async with factory() as audit_session:
        rows = (
            (
                await audit_session.execute(
                    select(AuditEventModel).where(
                        AuditEventModel.action == "beta.redeemed"
                    )
                )
            )
            .scalars()
            .all()
        )
        assert rows
        for row in rows:
            assert "BETA-" not in json.dumps(row.detail)


async def test_beta_expiry_revocation_and_admin_gates(
    app, client, platform_admin_headers  # type: ignore[no-untyped-def]
) -> None:
    # expired invite
    expired_invite = await client.post(
        "/api/v1/commercial/beta/invites",
        json={
            "cohort": "kumasi-01",
            "max_redemptions": 5,
            "expires_at": _iso(datetime.now(UTC) - timedelta(hours=1)),
        },
        headers=platform_admin_headers,
    )
    assert expired_invite.status_code == 201
    await client.post(
        "/api/v1/auth/register",
        json={
            "email": "beta-late@example.com",
            "password": "Password123!",
            "display_name": "Late",
        },
    )
    late_login = await client.post(
        "/api/v1/auth/login",
        json={"email": "beta-late@example.com", "password": "Password123!"},
    )
    late_headers = {"Authorization": f"Bearer {late_login.json()['access_token']}"}
    expired_redeem = await client.post(
        "/api/v1/commercial/beta/redeem",
        json={
            "code": expired_invite.json()["code"],
            "accept_terms_version": beta_program.BETA_TERMS_VERSION,
        },
        headers=late_headers,
    )
    assert expired_redeem.status_code == 409
    assert "expired" in expired_redeem.json()["detail"]

    # revocation: a live invite is revoked; redemption afterwards refused
    fresh_user = await client.post(
        "/api/v1/auth/register",
        json={
            "email": "beta-revoke@example.com",
            "password": "Password123!",
            "display_name": "Revoke Target",
        },
    )
    assert fresh_user.status_code == 201
    revoke_login = await client.post(
        "/api/v1/auth/login",
        json={"email": "beta-revoke@example.com", "password": "Password123!"},
    )
    revoke_headers = {
        "Authorization": f"Bearer {revoke_login.json()['access_token']}"
    }
    live = await client.post(
        "/api/v1/commercial/beta/invites",
        json={"cohort": "tema-01", "max_redemptions": 5},
        headers=platform_admin_headers,
    )
    assert live.status_code == 201
    revoked = await client.post(
        f"/api/v1/commercial/beta/invites/{live.json()['id']}/revoke",
        headers=platform_admin_headers,
    )
    assert revoked.status_code == 200
    assert revoked.json()["revoked_at"] is not None
    redeem_after = await client.post(
        "/api/v1/commercial/beta/redeem",
        json={
            "code": live.json()["code"],
            "accept_terms_version": beta_program.BETA_TERMS_VERSION,
        },
        headers=revoke_headers,
    )
    assert redeem_after.status_code == 409
    assert "revoked" in redeem_after.json()["detail"]
    double_revoke = await client.post(
        f"/api/v1/commercial/beta/invites/{live.json()['id']}/revoke",
        headers=platform_admin_headers,
    )
    assert double_revoke.status_code == 409

    # admin invite list carries codes with redemption reconciliation
    listing = await client.get(
        "/api/v1/commercial/beta/invites", headers=platform_admin_headers
    )
    assert listing.status_code == 200
    assert all(row["code"].startswith("BETA-") for row in listing.json())

    # non-admin cannot list invites or participants
    member_list = await client.get(
        "/api/v1/commercial/beta/invites", headers=revoke_headers
    )
    assert member_list.status_code == 403
    member_participants = await client.get(
        "/api/v1/commercial/beta/participants", headers=revoke_headers
    )
    assert member_participants.status_code == 403

    del app  # app fixture retained for parity with the HTTP-client tests


async def test_beta_terms_doc_matches_pinned_version() -> None:
    """docs/BETA_TERMS.md carries the EXACT pinned version string."""
    doc = (Path(__file__).parent.parent / "docs" / "BETA_TERMS.md").read_text(
        encoding="utf-8"
    )
    assert beta_program.BETA_TERMS_VERSION in doc
    assert "UNAVAILABLE" in doc
