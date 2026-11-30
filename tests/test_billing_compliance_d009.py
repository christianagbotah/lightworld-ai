"""DIRECTIVE 009 Task 6: Hubtel contract verification and production gates.

Commercial readiness is a REVIEWED decision:
  * an approved review requires every checklist item verified (a request
    marked approved with gaps is converted to a refusal naming them);
  * production paid checkouts stay closed until the LATEST review is
    an approval - and re-close immediately on a later refusal;
  * even with the review approved, production requires a REAL (non-sandbox)
    payment provider;
  * the HubtelProductionProvider construction is itself doubly gated
    (credentials + webhook secret + explicit enable).
"""
from __future__ import annotations

import pytest

from lightworld_ai.billing.compliance import (
    ComplianceError,
    HubtelReadinessInput,
    production_payments_allowed,
    readiness_state,
    record_hubtel_readiness,
)
from lightworld_ai.billing.providers import (
    HubtelProductionProvider,
    OfflineSandboxProvider,
)
from lightworld_ai.billing.service import subscribe
from lightworld_ai.models import TenantModel, UserModel


def _full_payload(decision: str = "approved") -> HubtelReadinessInput:
    return HubtelReadinessInput(
        contract_reference="HUBTEL-CONTRACT-2026-001",
        decision=decision,
        merchant_account_verified=True,
        settlement_account_verified=True,
        webhook_secret_configured=True,
        webhook_signature_verified=True,
        rates_and_fees_reviewed=True,
        support_and_dispute_contacts_confirmed=True,
        data_processing_terms_reviewed=True,
    )


class TestReadinessReview:
    async def test_incomplete_approval_converted_to_refusal(self, app) -> None:  # type: ignore[no-untyped-def]
        """A review marked approved with gaps never approves: it records
        a REFUSAL naming the unverified items (fail-closed)."""
        factory = app.state.session_factory
        payload = HubtelReadinessInput(
            contract_reference="HUBTEL-CONTRACT-2026-002",
            decision="approved",
            merchant_account_verified=True,
            settlement_account_verified=True,
            webhook_secret_configured=False,
            webhook_signature_verified=False,
            rates_and_fees_reviewed=True,
            support_and_dispute_contacts_confirmed=True,
            data_processing_terms_reviewed=True,
        )
        async with factory() as session:
            record = await record_hubtel_readiness(
                session, reviewed_by="cfo@lightworld.local", payload=payload
            )
            await session.commit()
        assert record.decision == "refused"
        assert "approval refused because the review is incomplete" in record.notes
        assert "webhook_secret_configured" in record.notes
        assert "webhook_signature_verified" in record.notes
        assert record.reviewed_by == "cfo@lightworld.local"

    async def test_full_review_approves_and_gates_production(self, app) -> None:  # type: ignore[no-untyped-def]
        factory = app.state.session_factory
        async with factory() as session:
            assert await production_payments_allowed(session) is False
            record = await record_hubtel_readiness(
                session,
                reviewed_by="cfo@lightworld.local",
                payload=_full_payload(),
            )
            await session.commit()
        assert record.decision == "approved"
        async with factory() as session:
            assert await production_payments_allowed(session) is True
            state = await readiness_state(session)
            assert state["production_payments_allowed"] is True
            assert state["contract_reference"] == "HUBTEL-CONTRACT-2026-001"

    async def test_later_refusal_re_closes_production(self, app) -> None:  # type: ignore[no-untyped-def]
        factory = app.state.session_factory
        async with factory() as session:
            await record_hubtel_readiness(
                session, reviewed_by="cfo@lightworld.local", payload=_full_payload()
            )
            await session.commit()
        async with factory() as session:
            assert await production_payments_allowed(session) is True
            await record_hubtel_readiness(
                session,
                reviewed_by="cfo@lightworld.local",
                payload=HubtelReadinessInput(
                    contract_reference="HUBTEL-CONTRACT-2026-001",
                    decision="refused",
                    merchant_account_verified=True,
                    settlement_account_verified=True,
                    webhook_secret_configured=True,
                    webhook_signature_verified=True,
                    rates_and_fees_reviewed=False,
                    support_and_dispute_contacts_confirmed=True,
                    data_processing_terms_reviewed=True,
                    notes="fees changed after review",
                ),
            )
            await session.commit()
        async with factory() as session:
            assert await production_payments_allowed(session) is False
            state = await readiness_state(session)
            assert state["latest_decision"] == "refused"

    def test_missing_contract_reference_refused(self) -> None:
        with pytest.raises(ComplianceError, match="contract reference is required"):
            HubtelReadinessInput(
                contract_reference="  ",
                decision="approved",
                merchant_account_verified=True,
                settlement_account_verified=True,
                webhook_secret_configured=True,
                webhook_signature_verified=True,
                rates_and_fees_reviewed=True,
                support_and_dispute_contacts_confirmed=True,
                data_processing_terms_reviewed=True,
            )
        with pytest.raises(ComplianceError, match="decision must be one of"):
            HubtelReadinessInput(
                contract_reference="c",
                decision="maybe",
                merchant_account_verified=True,
                settlement_account_verified=True,
                webhook_secret_configured=True,
                webhook_signature_verified=True,
                rates_and_fees_reviewed=True,
                support_and_dispute_contacts_confirmed=True,
                data_processing_terms_reviewed=True,
            )

    async def test_reviewer_identity_required(self, app) -> None:  # type: ignore[no-untyped-def]
        factory = app.state.session_factory
        async with factory() as session:
            with pytest.raises(ComplianceError, match="reviewer identity"):
                await record_hubtel_readiness(
                    session, reviewed_by="  ", payload=_full_payload()
                )


class TestProductionSubscribeGate:
    async def test_production_paid_checkout_closed_without_review(
        self, app
    ) -> None:  # type: ignore[no-untyped-def]
        """Production paid checkouts refuse until the readiness review is
        approved - the PR #5 commercial guard, now driven by the review."""
        factory = app.state.session_factory
        async with factory() as session:
            session.add(TenantModel(id="t-gate-1", name="Gate One Tenant"))
            user = UserModel(
                id="u-gate-1",
                tenant_id="t-gate-1",
                email="gate-1@example.com",
                password_hash="hash",
                display_name="Gate One",
                role="member",
            )
            session.add(user)
            await session.commit()
        async with factory() as session:
            with pytest.raises(Exception, match="contract-verification review"):
                await subscribe(
                    session,
                    tenant_id="t-gate-1",
                    plan_code="pro",
                    payment_provider=OfflineSandboxProvider(),
                    customer_email="gate-1@example.com",
                    actor="tenant-admin",
                    environment="production",
                )

    async def test_production_paid_checkout_requires_real_provider(
        self, app
    ) -> None:  # type: ignore[no-untyped-def]
        """Even with the review approved, the offline sandbox ledger can
        never serve production paid checkouts."""
        factory = app.state.session_factory
        async with factory() as session:
            session.add(TenantModel(id="t-gate-2", name="Gate Two Tenant"))
            user = UserModel(
                id="u-gate-2",
                tenant_id="t-gate-2",
                email="gate-2@example.com",
                password_hash="hash",
                display_name="Gate Two",
                role="member",
            )
            session.add(user)
            await record_hubtel_readiness(
                session, reviewed_by="cfo@lightworld.local", payload=_full_payload()
            )
            await session.commit()
        async with factory() as session:
            with pytest.raises(Exception, match="real payment provider"):
                await subscribe(
                    session,
                    tenant_id="t-gate-2",
                    plan_code="pro",
                    payment_provider=OfflineSandboxProvider(),
                    customer_email="gate-2@example.com",
                    actor="tenant-admin",
                    environment="production",
                )

    async def test_non_production_environments_unaffected(self, app) -> None:  # type: ignore[no-untyped-def]
        """Dev/staging flows keep working exactly as before (sandbox
        ledger, pending subscription, settlement-gated activation)."""
        factory = app.state.session_factory
        async with factory() as session:
            session.add(TenantModel(id="t-gate-3", name="Gate Three Tenant"))
            user = UserModel(
                id="u-gate-3",
                tenant_id="t-gate-3",
                email="gate-3@example.com",
                password_hash="hash",
                display_name="Gate Three",
                role="member",
            )
            session.add(user)
            await session.commit()
        async with factory() as session:
            subscription, checkout, transaction = await subscribe(
                session,
                tenant_id="t-gate-3",
                plan_code="pro",
                payment_provider=OfflineSandboxProvider(),
                customer_email="gate-3@example.com",
                actor="tenant-admin",
                environment="dev",
            )
            await session.commit()
        assert checkout is not None and checkout.sandbox is True
        assert transaction is not None and transaction.status == "pending"
        assert subscription.status == "pending"


class TestHubtelProductionProvider:
    def test_construction_requires_webhook_secret(self) -> None:
        with pytest.raises(ValueError, match="webhook secret"):
            HubtelProductionProvider("client-id", "client-secret", "")
        with pytest.raises(ValueError, match="production client credentials"):
            HubtelProductionProvider("", "", "webhook-secret")

    def test_webhook_verification_hmac(self) -> None:
        from lightworld_ai.billing.providers import webhook_signature

        provider = HubtelProductionProvider(
            "client-id", "client-secret", "the-webhook-secret"
        )
        body = b'{"status":"success","amount":150.0}'
        signature = webhook_signature("the-webhook-secret", body)
        assert provider.verify_webhook(raw_body=body, signature=signature).valid
        assert not provider.verify_webhook(
            raw_body=body, signature="0" * 64
        ).valid
        assert not provider.verify_webhook(
            raw_body=body + b"x", signature=signature
        ).valid


class TestReadinessAdminApi:
    async def test_readiness_review_via_api(
        self, client, platform_admin_headers
    ) -> None:  # type: ignore[no-untyped-def]
        # Incomplete approval -> refusal naming the gaps.
        incomplete = await client.post(
            "/api/v1/admin/billing/hubtel/readiness",
            json={
                "contract_reference": "HUBTEL-API-001",
                "decision": "approved",
                "merchant_account_verified": True,
                "settlement_account_verified": True,
            },
            headers=platform_admin_headers,
        )
        assert incomplete.status_code == 201, incomplete.text
        body = incomplete.json()
        assert body["decision"] == "refused"
        assert body["production_payments_allowed"] is False

        # The complete review approves and opens the gate.
        complete = await client.post(
            "/api/v1/admin/billing/hubtel/readiness",
            json={
                "contract_reference": "HUBTEL-API-001",
                "decision": "approved",
                "merchant_account_verified": True,
                "settlement_account_verified": True,
                "webhook_secret_configured": True,
                "webhook_signature_verified": True,
                "rates_and_fees_reviewed": True,
                "support_and_dispute_contacts_confirmed": True,
                "data_processing_terms_reviewed": True,
            },
            headers=platform_admin_headers,
        )
        assert complete.status_code == 201, complete.text
        assert complete.json()["decision"] == "approved"
        assert complete.json()["production_payments_allowed"] is True

        state = await client.get(
            "/api/v1/admin/billing/hubtel/readiness",
            headers=platform_admin_headers,
        )
        assert state.status_code == 200
        assert state.json()["production_payments_allowed"] is True

    async def test_readiness_requires_platform_admin(
        self, client, auth_headers
    ) -> None:  # type: ignore[no-untyped-def]
        refused = await client.post(
            "/api/v1/admin/billing/hubtel/readiness",
            json={"contract_reference": "x", "decision": "approved"},
            headers=auth_headers,
        )
        assert refused.status_code == 403
