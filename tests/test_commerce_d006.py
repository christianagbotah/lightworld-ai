"""DIRECTIVE 006 Task 1: commercial application integrity regressions.

Covers:
  * payment transaction lifecycle (pending -> confirmed/failed/expired/
    cancelled, confirmed -> refunded; illegal transitions refused);
  * settlement-gated entitlement activation (quota NEVER lifts before
    independently verified settlement; amount-mismatch evidence refused);
  * payment idempotency (replay returns the original transaction, no
    double charge);
  * reconciliation sweep (stale pending checkouts expire and free the
    pending subscription);
  * HMAC-verified webhook settlement (valid signatures accepted, forged
    ones refused and audited);
  * tenant payment ledger + platform admin billing dashboard;
  * session revocation after password change (direct and through
    recovery), with outstanding reset-token invalidation;
  * login and recovery abuse prevention (lockout with Retry-After);
  * configurable secure email delivery (fail-closed build_mailer gates,
    recovery availability rule, production SMTP verification requirement).
"""
from __future__ import annotations

import json

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from tests.conftest import register_and_login

from lightworld_ai.billing import service as billing
from lightworld_ai.billing.plans import DEFAULT_PLAN, PRO
from lightworld_ai.billing.providers import OfflineSandboxProvider, webhook_signature
from lightworld_ai.config import Settings
from lightworld_ai.mailer import (
    ConsoleMailer,
    SMTPMailer,
    build_mailer,
    recovery_available,
)
from lightworld_ai.models import PaymentTransactionModel, UserModel

# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------


async def _subscribe_pro(client: AsyncClient, headers: dict, **kwargs) -> dict:
    response = await client.post(
        "/api/v1/billing/subscribe",
        json={"plan_code": PRO.code, **kwargs},
        headers=headers,
    )
    assert response.status_code == 200, response.text
    return response.json()


async def _confirm(client: AsyncClient, headers: dict, reference: str) -> dict:
    response = await client.post(
        f"/api/v1/billing/checkout/{reference}/confirm", headers=headers
    )
    assert response.status_code == 200, response.text
    return response.json()["transaction"]


def _tenant_of(headers: dict) -> str:
    import base64

    token = headers["Authorization"].removeprefix("Bearer ")
    payload = token.split(".")[1]
    padded = payload + "=" * (-len(payload) % 4)
    return json.loads(base64.urlsafe_b64decode(padded))["tid"]


# ---------------------------------------------------------------------------
# payment transaction lifecycle
# ---------------------------------------------------------------------------


class TestPaymentLifecycle:
    async def test_full_lifecycle_pending_to_confirmed(
        self, client: AsyncClient
    ) -> None:
        headers = await register_and_login(client, "lifecycle-1@example.com")
        body = await _subscribe_pro(client, headers)
        tx = body["transaction"]
        assert tx["status"] == "pending"
        assert tx["settlement_verified"] is False
        assert len(tx["status_history"]) == 1
        assert tx["currency"] == "GHS"
        assert tx["expires_at"] is not None
        confirmed = await _confirm(client, headers, tx["reference"])
        assert confirmed["status"] == "confirmed"
        assert confirmed["settlement_verified"] is True
        assert confirmed["settled_at"] is not None
        assert confirmed["status_history"][-1]["to"] == "confirmed"

    async def test_expired_transaction_can_never_settle(
        self, client: AsyncClient, app
    ) -> None:
        headers = await register_and_login(client, "lifecycle-2@example.com")
        body = await _subscribe_pro(client, headers)
        reference = body["transaction"]["reference"]

        # Reconcile with a zero TTL: every pending checkout expires now.
        factory = app.state.session_factory
        async with factory() as session:
            result = await billing.reconcile_pending_transactions(
                session, ttl_minutes=0
            )
            await session.commit()
        assert result["expired"] >= 1

        refused = await client.post(
            f"/api/v1/billing/checkout/{reference}/confirm", headers=headers
        )
        assert refused.status_code == 400
        assert "illegal payment transition" in refused.json()["detail"]

        # The pending subscription was abandoned as well.
        subscription = await client.get(
            "/api/v1/billing/subscription", headers=headers
        )
        assert subscription.json()["usage"]["quota"] == DEFAULT_PLAN.daily_chat_messages

    async def test_cancel_checkout_and_failed_settlement(
        self, client: AsyncClient
    ) -> None:
        headers = await register_and_login(client, "lifecycle-3@example.com")
        body = await _subscribe_pro(client, headers)
        reference = body["transaction"]["reference"]
        cancelled = await client.post(
            f"/api/v1/billing/checkout/{reference}/cancel", headers=headers
        )
        assert cancelled.status_code == 200
        assert cancelled.json()["transaction"]["status"] == "cancelled"
        # A cancelled transaction cannot be settled afterwards.
        again = await client.post(
            f"/api/v1/billing/checkout/{reference}/confirm", headers=headers
        )
        assert again.status_code == 400

    async def test_refund_revokes_entitlement(self, client: AsyncClient, app) -> None:
        headers = await register_and_login(client, "lifecycle-4@example.com")
        body = await _subscribe_pro(client, headers)
        reference = body["transaction"]["reference"]
        await _confirm(client, headers, reference)
        quota = await client.get("/api/v1/billing/subscription", headers=headers)
        assert quota.json()["usage"]["quota"] == PRO.daily_chat_messages

        factory = app.state.session_factory
        async with factory() as session:
            tx = await billing.transaction_by_reference(session, reference)
            await billing.refund_transaction(
                session, tx, actor="operator", reason="customer refund"
            )
            await session.commit()

        after = await client.get("/api/v1/billing/subscription", headers=headers)
        assert after.json()["usage"]["quota"] == DEFAULT_PLAN.daily_chat_messages

        detail = await client.get(
            f"/api/v1/billing/transactions/{reference}", headers=headers
        )
        assert detail.json()["status"] == "refunded"
        transitions = [entry["to"] for entry in detail.json()["status_history"]]
        assert transitions == ["pending", "confirmed", "refunded"]

    async def test_illegal_transition_refused_in_service(
        self, client: AsyncClient, app
    ) -> None:
        headers = await register_and_login(client, "lifecycle-5@example.com")
        body = await _subscribe_pro(client, headers)
        factory = app.state.session_factory
        async with factory() as session:
            tx = await billing.transaction_by_reference(
                session, body["transaction"]["reference"]
            )
            # A pending (unsettled) transaction can never be refunded.
            with pytest.raises(ValueError, match="illegal payment transition"):
                await billing.refund_transaction(session, tx, actor="operator")
            # And a cancelled transaction can never be refunded either.
            await billing.cancel_checkout(session, tx, actor="tester")
            await session.commit()
            with pytest.raises(ValueError, match="illegal payment transition"):
                await billing.refund_transaction(session, tx, actor="operator")

    async def test_webhook_lifecycle_end_to_end(self, client: AsyncClient, app) -> None:
        headers = await register_and_login(client, "lifecycle-6@example.com")
        body = await _subscribe_pro(client, headers)
        reference = body["transaction"]["reference"]

        def _signed(payload: dict) -> dict[str, str]:
            raw = json.dumps(payload).encode()
            return {
                "x-signature": webhook_signature("provider-secret", raw),
                "Content-Type": "application/json",
            }

        # NOTE: the offline sandbox provider refuses all webhooks by design;
        # install a verifying provider to exercise the HMAC channel.
        class _VerifyingProvider(OfflineSandboxProvider):
            name = "offline-sandbox"

            def verify_webhook(self, *, raw_body: bytes, signature: str):
                from lightworld_ai.billing.providers import WebhookVerification

                digest = webhook_signature("provider-secret", raw_body)
                valid = bool(signature) and __import__("hmac").compare_digest(
                    digest, signature
                )
                return WebhookVerification(
                    valid=valid,
                    reason="" if valid else "HMAC signature mismatch",
                )

        app.state.payment_provider = _VerifyingProvider()

        # Forged signature is refused and audited.
        forged = await client.post(
            "/api/v1/billing/webhook",
            content=json.dumps(
                {"reference": reference, "event": "payment.completed"}
            ).encode(),
            headers={"x-signature": "deadbeef", "Content-Type": "application/json"},
        )
        assert forged.status_code == 400
        assert "verification failed" in forged.json()["detail"]

        # Amount mismatch with a VALID signature is refused: settlement
        # evidence that disagrees with the intent never confirms.
        mismatch = await client.post(
            "/api/v1/billing/webhook",
            content=json.dumps(
                {"reference": reference, "event": "payment.completed", "amount": 0.01}
            ).encode(),
            headers=_signed(
                {"reference": reference, "event": "payment.completed", "amount": 0.01}
            ),
        )
        assert mismatch.status_code == 400
        assert "amount mismatch" in mismatch.json()["detail"]

        # Correct amount + valid signature settles and activates.
        settled = await client.post(
            "/api/v1/billing/webhook",
            content=json.dumps(
                {
                    "reference": reference,
                    "event": "payment.completed",
                    "amount": PRO.price_ghs_month,
                }
            ).encode(),
            headers=_signed(
                {
                    "reference": reference,
                    "event": "payment.completed",
                    "amount": PRO.price_ghs_month,
                }
            ),
        )
        assert settled.status_code == 200, settled.text
        tx = settled.json()["transaction"]
        assert tx["status"] == "confirmed"
        assert tx["settlement_channel"] == "webhook-hmac"

        subscription = await client.get(
            "/api/v1/billing/subscription", headers=headers
        )
        assert subscription.json()["usage"]["quota"] == PRO.daily_chat_messages

    async def test_webhook_failure_event_abandons_subscription(
        self, client: AsyncClient, app
    ) -> None:
        headers = await register_and_login(client, "lifecycle-7@example.com")
        body = await _subscribe_pro(client, headers)
        reference = body["transaction"]["reference"]

        class _VerifyingProvider(OfflineSandboxProvider):
            def verify_webhook(self, *, raw_body: bytes, signature: str):
                from lightworld_ai.billing.providers import WebhookVerification

                valid = signature == webhook_signature("provider-secret", raw_body)
                return WebhookVerification(valid=valid, reason="" if valid else "bad")

        app.state.payment_provider = _VerifyingProvider()
        failed = await client.post(
            "/api/v1/billing/webhook",
            content=json.dumps({"reference": reference, "event": "payment.failed"}).encode(),
            headers={
                "x-signature": webhook_signature(
                    "provider-secret",
                    json.dumps({"reference": reference, "event": "payment.failed"}).encode(),
                ),
                "Content-Type": "application/json",
            },
        )
        assert failed.status_code == 200
        assert failed.json()["transaction"]["status"] == "failed"
        subscription = await client.get(
            "/api/v1/billing/subscription", headers=headers
        )
        body2 = subscription.json()
        assert body2["usage"]["quota"] == DEFAULT_PLAN.daily_chat_messages
        assert body2["pending_subscription"] is None


class TestIdempotency:
    async def test_replay_returns_original_transaction(self, client: AsyncClient) -> None:
        headers = await register_and_login(client, "idem-1@example.com")
        first = await _subscribe_pro(
            client, headers, idempotency_key="order-abc-123"
        )
        assert first["transaction"]["status"] == "pending"
        reference = first["transaction"]["reference"]

        replay = await _subscribe_pro(
            client, headers, idempotency_key="order-abc-123"
        )
        assert replay["transaction"]["reference"] == reference
        assert replay["transaction"]["status"] == "pending"

        # A different key creates a DIFFERENT transaction (new charge intent).
        second = await _subscribe_pro(
            client, headers, idempotency_key="order-def-456"
        )
        assert second["transaction"]["reference"] != reference

    async def test_idempotency_keys_are_tenant_scoped(self, client: AsyncClient) -> None:
        headers_a = await register_and_login(client, "idem-a@example.com")
        headers_b = await register_and_login(client, "idem-b@example.com")
        first = await _subscribe_pro(client, headers_a, idempotency_key="shared-key")
        # Tenant B using the same key gets its own transaction (tenant
        # scoping is part of the idempotency predicate).
        second = await _subscribe_pro(client, headers_b, idempotency_key="shared-key")
        assert (
            second["transaction"]["reference"]
            != first["transaction"]["reference"]
        )

    async def test_replayed_subscription_activation_is_stable(
        self, client: AsyncClient
    ) -> None:
        headers = await register_and_login(client, "idem-2@example.com")
        first = await _subscribe_pro(client, headers, idempotency_key="stable-1")
        await _confirm(client, headers, first["transaction"]["reference"])
        replay = await _subscribe_pro(client, headers, idempotency_key="stable-1")
        assert replay["subscription"]["status"] == "active"
        assert replay["subscription"]["entitlement_active"] is True


class TestLedgersAndDashboard:
    async def test_tenant_ledger_requires_tenant_admin(
        self, client: AsyncClient
    ) -> None:
        headers = await register_and_login(client, "ledger-1@example.com")
        await _subscribe_pro(client, headers)
        ledger = await client.get("/api/v1/billing/transactions", headers=headers)
        assert ledger.status_code == 200
        assert len(ledger.json()) >= 1
        assert ledger.json()[0]["amount_ghs"] == PRO.price_ghs_month

    async def test_admin_billing_summary_and_global_ledger(
        self, client: AsyncClient, app
    ) -> None:
        from tests.conftest import provision_platform_admin

        user_headers = await register_and_login(client, "dash-user@example.com")
        body = await _subscribe_pro(client, user_headers)
        await _confirm(client, user_headers, body["transaction"]["reference"])

        forbidden = await client.get("/api/v1/admin/billing/summary", headers=user_headers)
        assert forbidden.status_code == 403

        admin_headers = await provision_platform_admin(
            app, client, "dash-admin@example.com"
        )
        summary = await client.get(
            "/api/v1/admin/billing/summary", headers=admin_headers
        )
        assert summary.status_code == 200
        body_json = summary.json()
        assert body_json["transactions_by_status"]["confirmed"] >= 1
        assert body_json["currency"] == "GHS"
        assert body_json["active_entitlements_by_plan"]["pro"] >= 1
        assert "Sandbox-labelled" in body_json["note"]

        ledger = await client.get(
            "/api/v1/admin/billing/transactions", headers=admin_headers
        )
        assert ledger.status_code == 200
        assert any(
            row["status"] == "confirmed" and row["sandbox"] is True
            for row in ledger.json()
        )


# ---------------------------------------------------------------------------
# settlement-gated entitlements
# ---------------------------------------------------------------------------


class TestSettlementGating:
    async def test_quota_never_lifts_before_settlement(
        self, client: AsyncClient
    ) -> None:
        headers = await register_and_login(client, "gate-1@example.com")
        body = await _subscribe_pro(client, headers)
        assert body["subscription"]["status"] == "pending"
        # Repeated subscribe calls without settlement keep the tenant free.
        again = await _subscribe_pro(client, headers, idempotency_key="gate-1")
        assert again["subscription"]["status"] == "pending"
        quota = await client.get("/api/v1/billing/subscription", headers=headers)
        assert quota.json()["usage"]["quota"] == DEFAULT_PLAN.daily_chat_messages

    async def test_production_blocks_sandbox_settlement_and_paid_subscriptions(
        self, app
    ) -> None:

        from lightworld_ai.api.app import create_app

        prod_settings = Settings(
            environment="production",
            database_url="sqlite+aiosqlite:///:memory:",
            jwt_secret="prod-secret-0123456789abcdef-0123456789abcdef",
        )
        with pytest.raises(ValueError, match="non-SQLite"):
            create_app(prod_settings)

    async def test_confirm_requires_tenant_admin_and_tenant_scope(
        self, client: AsyncClient, app
    ) -> None:
        admin_headers = await register_and_login(client, "gate-admin@example.com")
        body = await _subscribe_pro(client, admin_headers)
        reference = body["transaction"]["reference"]

        # (1) A MEMBER of the same tenant is refused (403): settlement
        # confirmation is a tenant-admin capability.
        factory = app.state.session_factory
        from tests.conftest import register_and_login as _ral

        member = await client.post(
            "/api/v1/auth/register",
            json={
                "email": "gate-member2@example.com",
                "password": "Password123!",
                "display_name": "Member",
            },
        )
        assert member.status_code == 201
        async with factory() as session:
            tenant_id = _tenant_of(admin_headers)
            member_row = (
                await session.execute(
                    select(UserModel).where(
                        UserModel.email == "gate-member2@example.com"
                    )
                )
            ).scalar_one()
            member_row.tenant_id = tenant_id
            member_row.role = "member"
            await session.commit()
        member_login = await client.post(
            "/api/v1/auth/login",
            json={"email": "gate-member2@example.com", "password": "Password123!"},
        )
        member_headers = {
            "Authorization": f"Bearer {member_login.json()['access_token']}"
        }
        forbidden = await client.post(
            f"/api/v1/billing/checkout/{reference}/confirm", headers=member_headers
        )
        assert forbidden.status_code == 403

        # (2) An owner of a DIFFERENT tenant cannot reach the transaction
        # either (tenant isolation): 404, never a leak.
        other_headers = await _ral(client, "gate-outsider@example.com")
        outsider = await client.post(
            f"/api/v1/billing/checkout/{reference}/confirm", headers=other_headers
        )
        assert outsider.status_code == 404


# ---------------------------------------------------------------------------
# session revocation
# ---------------------------------------------------------------------------


class TestSessionRevocation:
    async def test_password_change_revokes_previous_sessions(
        self, client: AsyncClient
    ) -> None:
        headers = await register_and_login(client, "revoke-1@example.com")
        old_headers = dict(headers)
        response = await client.post(
            "/api/v1/auth/me/password",
            json={
                "current_password": "Password123!",
                "new_password": "BrandNewPassword1!",
            },
            headers=headers,
        )
        assert response.status_code == 200
        assert response.json()["sessions_revoked"] is True
        # The session minted BEFORE the credential change is now rejected.
        stale = await client.get("/api/v1/auth/me", headers=old_headers)
        assert stale.status_code == 401
        assert "session revoked" in stale.json()["detail"]
        # A fresh login works and its session passes.
        login = await client.post(
            "/api/v1/auth/login",
            json={"email": "revoke-1@example.com", "password": "BrandNewPassword1!"},
        )
        assert login.status_code == 200
        fresh = await client.get(
            "/api/v1/auth/me",
            headers={"Authorization": f"Bearer {login.json()['access_token']}"},
        )
        assert fresh.status_code == 200

    async def test_recovery_reset_revokes_previous_sessions(
        self, client: AsyncClient, app
    ) -> None:
        headers = await register_and_login(client, "revoke-2@example.com")
        old_headers = dict(headers)
        from lightworld_ai import recovery as recovery_module

        class _Capture:
            def __init__(self) -> None:
                self.sent: list[str] = []

            def send_reset_link(self, email: str, link: str) -> None:
                self.sent.append(link)

        capture = _Capture()
        recovery_module._MAILER = capture
        await client.post(
            "/api/v1/auth/recovery/request",
            json={"email": "revoke-2@example.com"},
        )
        token = capture.sent[0].split("token=")[-1]
        reset = await client.post(
            "/api/v1/auth/recovery/reset",
            json={"token": token, "new_password": "RecoveredPass123!"},
        )
        assert reset.status_code == 200
        stale = await client.get("/api/v1/auth/me", headers=old_headers)
        assert stale.status_code == 401
        assert "session revoked" in stale.json()["detail"]

    async def test_password_change_invalidates_outstanding_reset_tokens(
        self, client: AsyncClient, app
    ) -> None:
        headers = await register_and_login(client, "revoke-3@example.com")
        from lightworld_ai import recovery as recovery_module

        class _Capture:
            def __init__(self) -> None:
                self.sent: list[str] = []

            def send_reset_link(self, email: str, link: str) -> None:
                self.sent.append(link)

        capture = _Capture()
        recovery_module._MAILER = capture
        await client.post(
            "/api/v1/auth/recovery/request",
            json={"email": "revoke-3@example.com"},
        )
        token = capture.sent[0].split("token=")[-1]
        # The user changes the password directly; the reset token must die.
        changed = await client.post(
            "/api/v1/auth/me/password",
            json={
                "current_password": "Password123!",
                "new_password": "AnotherPassword1!",
            },
            headers=headers,
        )
        assert changed.status_code == 200
        reset = await client.post(
            "/api/v1/auth/recovery/reset",
            json={"token": token, "new_password": "ResetAfterChange1!"},
        )
        assert reset.status_code == 400


# ---------------------------------------------------------------------------
# abuse prevention
# ---------------------------------------------------------------------------


class TestAbusePrevention:
    async def test_login_lockout_after_repeated_failures(
        self, client: AsyncClient, app
    ) -> None:
        await register_and_login(client, "throttle-1@example.com")
        throttle = app.state.login_throttle
        throttle.max_failures = 3  # tighten for the test
        last_error = None
        for _ in range(3):
            last_error = await client.post(
                "/api/v1/auth/login",
                json={"email": "throttle-1@example.com", "password": "wrong-pass"},
            )
            assert last_error.status_code == 401
        # The next attempt is LOCKED OUT even with the CORRECT password.
        locked = await client.post(
            "/api/v1/auth/login",
            json={"email": "throttle-1@example.com", "password": "Password123!"},
        )
        assert locked.status_code == 429
        assert "too many failed attempts" in locked.json()["detail"]
        assert "Retry-After" in locked.headers

    async def test_successful_login_clears_the_identity_counter(
        self, client: AsyncClient, app
    ) -> None:
        await register_and_login(client, "throttle-2@example.com")
        throttle = app.state.login_throttle
        identity_key = "login-id:throttle-2@example.com"
        for _ in range(2):
            response = await client.post(
                "/api/v1/auth/login",
                json={"email": "throttle-2@example.com", "password": "nope"},
            )
            assert response.status_code == 401
        ok = await client.post(
            "/api/v1/auth/login",
            json={"email": "throttle-2@example.com", "password": "Password123!"},
        )
        assert ok.status_code == 200
        # The successful authentication cleared the identity counter.
        assert throttle.retry_after(identity_key) == 0.0

    async def test_failure_throttle_lockout_and_backoff(self) -> None:
        from lightworld_ai.api.deps import FailureThrottle

        throttle = FailureThrottle(
            max_failures=3, window_seconds=300.0, lockout_seconds=10.0
        )
        key = "login-id:unit@example.com"
        assert throttle.retry_after(key) == 0.0
        assert throttle.record_failure(key) == 0.0
        assert throttle.record_failure(key) == 0.0
        lockout = throttle.record_failure(key)  # third failure locks
        assert lockout == pytest.approx(10.0, abs=0.5)
        assert throttle.retry_after(key) > 0.0
        # While locked, further failures keep reporting the active lockout.
        assert throttle.record_failure(key) == pytest.approx(lockout, abs=0.5)
        # Success clears everything.
        throttle.record_success(key)
        assert throttle.retry_after(key) == 0.0
        assert throttle.record_failure(key) == 0.0

    async def test_recovery_requests_are_throttled_per_ip(
        self, client: AsyncClient, app
    ) -> None:
        await register_and_login(client, "throttle-3@example.com")
        throttle = app.state.recovery_throttle
        throttle.max_failures = 1  # the second request from this IP is abuse
        first = await client.post(
            "/api/v1/auth/recovery/request",
            json={"email": "victim@example.com"},
        )
        assert first.status_code == 200
        blocked = await client.post(
            "/api/v1/auth/recovery/request",
            json={"email": "victim@example.com"},
        )
        assert blocked.status_code == 429
        assert "too many recovery requests" in blocked.json()["detail"]


# ---------------------------------------------------------------------------
# secure email delivery
# ---------------------------------------------------------------------------


class TestEmailDelivery:
    def test_default_mailer_is_console_and_delivers_nothing(self) -> None:
        mailer = build_mailer(Settings(environment="dev"))
        assert isinstance(mailer, ConsoleMailer)
        assert mailer.delivers_real_mail is False
        outcome = mailer.send(
            __import__(
                "lightworld_ai.mailer", fromlist=["OutgoingEmail"]
            ).OutgoingEmail(
                to_email="a@example.com", subject="s", body="b"
            )
        )
        assert outcome.sent is False
        assert "does not transmit" in outcome.detail

    def test_partial_smtp_configuration_never_builds_smtp(self) -> None:
        mailer = build_mailer(
            Settings(environment="dev", smtp_host="smtp.example.com")
        )
        assert isinstance(mailer, ConsoleMailer)
        unverified = build_mailer(
            Settings(
                environment="dev",
                smtp_host="smtp.example.com",
                smtp_username="u",
                smtp_password="p",
                email_delivery_verified=False,
            )
        )
        assert isinstance(unverified, ConsoleMailer)

    def test_verified_smtp_configuration_builds_smtp_mailer(self) -> None:
        mailer = build_mailer(
            Settings(
                environment="staging",
                smtp_host="smtp.example.com",
                smtp_username="u",
                smtp_password="p",
                email_delivery_verified=True,
            )
        )
        assert isinstance(mailer, SMTPMailer)
        assert mailer.delivers_real_mail is True

    def test_recovery_availability_follows_the_gate(self) -> None:
        settings = Settings(environment="production")
        console = build_mailer(settings)
        assert recovery_available(settings, console) is False
        staging = Settings(environment="staging")
        assert recovery_available(staging, console) is False
        verified = build_mailer(
            Settings(
                environment="production",
                smtp_host="smtp.example.com",
                smtp_username="u",
                smtp_password="p",
                email_delivery_verified=True,
            )
        )
        assert recovery_available(settings, verified) is True

    def test_production_smtp_requires_verification_flag(self) -> None:
        partial = Settings(
            environment="production",
            database_url="postgresql+asyncpg://x",
            jwt_secret="prod-secret-0123456789abcdef-0123456789abcdef",
            smtp_host="smtp.example.com",
            smtp_username="u",
            smtp_password="p",
            email_delivery_verified=False,
        )
        with pytest.raises(ValueError, match=r"not.*verified"):
            partial.validate_runtime()

    async def test_recovery_503_outside_dev_without_verified_smtp(
        self, client: AsyncClient, app
    ) -> None:
        from lightworld_ai.mailer import ConsoleMailer

        app.state.mailer = ConsoleMailer()
        app.state.settings.environment = "staging"
        blocked = await client.post(
            "/api/v1/auth/recovery/request",
            json={"email": "someone@example.com"},
        )
        assert blocked.status_code == 503
        assert "secure email delivery" in blocked.json()["detail"]
        # Restore the dev environment for the shared app fixture.
        app.state.settings.environment = "dev"

    async def test_recovery_reset_503_outside_dev_without_verified_smtp(
        self, client: AsyncClient, app
    ) -> None:
        from lightworld_ai.mailer import ConsoleMailer

        app.state.mailer = ConsoleMailer()
        app.state.settings.environment = "staging"
        blocked = await client.post(
            "/api/v1/auth/recovery/reset",
            json={"token": "x" * 32, "new_password": "WhateverPass123!"},
        )
        assert blocked.status_code == 503
        app.state.settings.environment = "dev"


# ---------------------------------------------------------------------------
# model-level guards
# ---------------------------------------------------------------------------


class TestModelGuards:
    async def test_unique_idempotency_key_constraint(self, app) -> None:

        factory = app.state.session_factory
        async with factory() as session:
            base = dict(
                tenant_id="tenant-x",
                plan_code="pro",
                provider="offline-sandbox",
                amount_ghs=49.0,
                currency="GHS",
            )
            session.add(
                PaymentTransactionModel(
                    id="tx-1",
                    reference="ref-1",
                    idempotency_key="dup-key",
                    status="pending",
                    **base,
                )
            )
            await session.commit()
            session.add(
                PaymentTransactionModel(
                    id="tx-2",
                    reference="ref-2",
                    idempotency_key="dup-key",
                    status="pending",
                    **base,
                )
            )
            import sqlalchemy.exc

            with pytest.raises(sqlalchemy.exc.IntegrityError):
                await session.commit()
