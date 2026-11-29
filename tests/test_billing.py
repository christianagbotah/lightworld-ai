"""DIRECTIVE 005 Task 5: commercial application regressions.

Covers:
  * profile management (display-name update, password change with
    current-password re-auth, wrong current password refused);
  * account recovery (enumeration-proof request, one-shot expiring token
    consumption, token reuse/expiry/unknown failures, audit);
  * plan catalog and subscription lifecycle (offline-sandbox activation is
    always labelled sandbox, downgrade/cancel, no double-activation);
  * payment provider gates (offline default, Hubtel sandbox requires
    credentials + explicit enable, unknown provider refused, webhook HMAC
    verification);
  * usage metering and quota enforcement (messages metered on send, quota
    exhausted => HTTP 429 with nothing metered or streamed, plan upgrade
    lifts the quota);
  * admin dashboard metrics (aggregates only, platform-admin only).
"""
from __future__ import annotations

import hashlib
import hmac
from datetime import UTC, datetime, timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from tests.conftest import register_and_login

from lightworld_ai.billing.plans import (
    CATALOG,
    DEFAULT_PLAN,
    PRO,
    USAGE_CHAT_MESSAGE,
)
from lightworld_ai.billing.providers import (
    OfflineSandboxProvider,
    webhook_signature,
)
from lightworld_ai.billing.service import (
    daily_usage_for,
    meter,
)
from lightworld_ai.config import Settings
from lightworld_ai.models import PasswordResetTokenModel


class TestProfileManagement:
    async def test_display_name_update(self, client: AsyncClient) -> None:
        headers = await register_and_login(client, "profile-1@example.com")
        response = await client.patch(
            "/api/v1/auth/me",
            json={"display_name": "Updated Name"},
            headers=headers,
        )
        assert response.status_code == 200, response.text
        assert response.json()["display_name"] == "Updated Name"
        me = await client.get("/api/v1/auth/me", headers=headers)
        assert me.json()["display_name"] == "Updated Name"

    async def test_password_change_requires_current_password(
        self, client: AsyncClient
    ) -> None:
        headers = await register_and_login(client, "profile-2@example.com")
        wrong = await client.post(
            "/api/v1/auth/me/password",
            json={"current_password": "not-the-password", "new_password": "NewPassword123!"},
            headers=headers,
        )
        assert wrong.status_code == 403
        good = await client.post(
            "/api/v1/auth/me/password",
            json={
                "current_password": "Password123!",
                "new_password": "BrandNewPassword1!",
            },
            headers=headers,
        )
        assert good.status_code == 200, good.text
        old_login = await client.post(
            "/api/v1/auth/login",
            json={"email": "profile-2@example.com", "password": "Password123!"},
        )
        assert old_login.status_code == 401
        new_login = await client.post(
            "/api/v1/auth/login",
            json={"email": "profile-2@example.com", "password": "BrandNewPassword1!"},
        )
        assert new_login.status_code == 200

    async def test_profile_requires_authentication(self, client: AsyncClient) -> None:
        response = await client.patch(
            "/api/v1/auth/me", json={"display_name": "Anon"}
        )
        assert response.status_code == 401


class _CaptureMailer:
    """Test mailer capturing reset links without printing."""

    def __init__(self) -> None:
        self.sent: list[str] = []

    def send_reset_link(self, email: str, link: str) -> None:
        self.sent.append(link)


def _capture_mailer() -> _CaptureMailer:
    from lightworld_ai import recovery

    mailer = _CaptureMailer()
    recovery._MAILER = mailer
    return mailer


class TestAccountRecovery:
    async def test_reset_roundtrip(self, client: AsyncClient, app) -> None:
        await register_and_login(client, "recover-1@example.com")
        mailer = _capture_mailer()
        response = await client.post(
            "/api/v1/auth/recovery/request",
            json={"email": "recover-1@example.com"},
        )
        assert response.status_code == 200, response.text
        assert "reset link has been sent" in response.json()["detail"]
        assert mailer.sent, "the dev mailer captured the reset link"

        token = mailer.sent[0].split("token=")[-1]
        reset = await client.post(
            "/api/v1/auth/recovery/reset",
            json={"token": token, "new_password": "RecoveredPass123!"},
        )
        assert reset.status_code == 200, reset.text
        login = await client.post(
            "/api/v1/auth/login",
            json={"email": "recover-1@example.com", "password": "RecoveredPass123!"},
        )
        assert login.status_code == 200

    async def test_reset_request_is_enumeration_proof(self, client: AsyncClient) -> None:
        existing = await client.post(
            "/api/v1/auth/recovery/request",
            json={"email": "recover-real@example.com"},
        )
        unknown = await client.post(
            "/api/v1/auth/recovery/request",
            json={"email": "no-such-account@example.com"},
        )
        assert existing.status_code == unknown.status_code == 200
        assert existing.json() == unknown.json()

    async def test_token_is_single_use(self, client: AsyncClient, app) -> None:
        await register_and_login(client, "recover-2@example.com")
        mailer = _capture_mailer()
        await client.post(
            "/api/v1/auth/recovery/request", json={"email": "recover-2@example.com"}
        )
        token = mailer.sent[0].split("token=")[-1]
        first = await client.post(
            "/api/v1/auth/recovery/reset",
            json={"token": token, "new_password": "FirstReset123!"},
        )
        assert first.status_code == 200
        second = await client.post(
            "/api/v1/auth/recovery/reset",
            json={"token": token, "new_password": "SecondReset123!"},
        )
        assert second.status_code == 400
        assert "already used" in second.json()["detail"]

    async def test_unknown_and_expired_tokens_fail(self, client: AsyncClient, app) -> None:
        await register_and_login(client, "recover-3@example.com")
        unknown = await client.post(
            "/api/v1/auth/recovery/reset",
            json={"token": "x" * 32, "new_password": "WhateverPass123!"},
        )
        assert unknown.status_code == 400
        assert "not recognized" in unknown.json()["detail"]

    async def test_expired_token_fails(self, client: AsyncClient, app) -> None:
        from tests.conftest import register_and_login

        # Expired token: create one directly with a past expiry.
        headers = await register_and_login(client, "recover-4@example.com")
        _ = headers
        from lightworld_ai.models import UserModel

        factory = app.state.session_factory
        async with factory() as session:
            user = (
                await session.execute(
                    select(UserModel).where(UserModel.email == "recover-4@example.com")
                )
            ).scalar_one()
            token = "expired-token-value-0123456789abcdef"
            session.add(
                PasswordResetTokenModel(
                    id="expired-1",
                    user_id=user.id,
                    token_hash=hashlib.sha256(token.encode()).hexdigest(),
                    expires_at=datetime.now(UTC) - timedelta(minutes=1),
                )
            )
            await session.commit()
        response = await client.post(
            "/api/v1/auth/recovery/reset",
            json={"token": token, "new_password": "TooLatePass123!"},
        )
        assert response.status_code == 400
        assert "expired" in response.json()["detail"]


class TestPlansAndSubscriptions:
    async def test_plan_catalog_is_public_to_authenticated_users(
        self, client: AsyncClient
    ) -> None:
        headers = await register_and_login(client, "plans-1@example.com")
        response = await client.get("/api/v1/billing/plans", headers=headers)
        assert response.status_code == 200
        plans = {plan["code"] for plan in response.json()}
        assert plans == {plan.code for plan in CATALOG}

    async def test_default_subscription_is_free_with_quota(
        self, client: AsyncClient
    ) -> None:
        headers = await register_and_login(client, "plans-2@example.com")
        response = await client.get("/api/v1/billing/subscription", headers=headers)
        assert response.status_code == 200
        body = response.json()
        assert body["subscription"]["status"] == "none"
        assert body["usage"]["quota"] == DEFAULT_PLAN.daily_chat_messages
        assert body["usage"]["remaining"] == DEFAULT_PLAN.daily_chat_messages

    async def test_subscribe_requires_settlement_then_activates(
        self, client: AsyncClient
    ) -> None:
        """DIRECTIVE 006 Task 1: paid plans activate ONLY after independently
        verified settlement (sandbox-ledger confirm in dev)."""
        headers = await register_and_login(client, "plans-3@example.com")
        response = await client.post(
            "/api/v1/billing/subscribe",
            json={"plan_code": PRO.code},
            headers=headers,
        )
        assert response.status_code == 200, response.text
        body = response.json()
        # The entitlement is NOT granted yet: settlement first.
        assert body["subscription"]["status"] == "pending"
        assert body["settlement_required"] is True
        assert body["transaction"]["status"] == "pending"
        assert body["transaction"]["amount_ghs"] == PRO.price_ghs_month
        assert body["transaction"]["sandbox"] is True
        reference = body["transaction"]["reference"]

        # Before settlement the quota stays on the free tier.
        quota = await client.get("/api/v1/billing/subscription", headers=headers)
        assert quota.json()["usage"]["quota"] == DEFAULT_PLAN.daily_chat_messages

        confirm = await client.post(
            f"/api/v1/billing/checkout/{reference}/confirm", headers=headers
        )
        assert confirm.status_code == 200, confirm.text
        confirmed = confirm.json()["transaction"]
        assert confirmed["status"] == "confirmed"
        assert confirmed["settlement_verified"] is True
        assert confirmed["settlement_channel"] == "sandbox-ledger"

        subscription = await client.get(
            "/api/v1/billing/subscription", headers=headers
        )
        sub_body = subscription.json()
        assert sub_body["subscription"]["status"] == "active"
        assert sub_body["subscription"]["entitlement_active"] is True
        assert sub_body["subscription"]["plan"] == PRO.code
        # The offline sandbox provider is always labelled sandbox.
        assert sub_body["subscription"]["sandbox"] is True
        assert sub_body["subscription"]["payment_provider"] == "offline-sandbox"
        assert sub_body["usage"]["quota"] == PRO.daily_chat_messages

    async def test_downgrade_and_cancel(self, client: AsyncClient) -> None:
        headers = await register_and_login(client, "plans-4@example.com")
        subscribe = await client.post(
            "/api/v1/billing/subscribe",
            json={"plan_code": PRO.code},
            headers=headers,
        )
        reference = subscribe.json()["transaction"]["reference"]
        confirm = await client.post(
            f"/api/v1/billing/checkout/{reference}/confirm", headers=headers
        )
        assert confirm.status_code == 200
        # Free downgrade cancels the paid subscription without payment.
        downgrade = await client.post(
            "/api/v1/billing/subscribe",
            json={"plan_code": DEFAULT_PLAN.code},
            headers=headers,
        )
        assert downgrade.status_code == 200
        assert downgrade.json()["subscription"]["plan"] == DEFAULT_PLAN.code
        cancel_response = await client.post(
            "/api/v1/billing/cancel", headers=headers
        )
        assert cancel_response.status_code == 200
        assert cancel_response.json()["subscription"]["status"] == "cancelled"
        again = await client.post("/api/v1/billing/cancel", headers=headers)
        assert again.status_code == 404

    async def test_unknown_plan_is_refused(self, client: AsyncClient) -> None:
        headers = await register_and_login(client, "plans-5@example.com")
        response = await client.post(
            "/api/v1/billing/subscribe",
            json={"plan_code": "enterprise"},
            headers=headers,
        )
        assert response.status_code == 400


class TestPaymentProviderGates:
    def test_default_is_offline_sandbox(self) -> None:
        from lightworld_ai.billing.providers import build_payment_provider

        provider = build_payment_provider(Settings(environment="dev"))
        assert isinstance(provider, OfflineSandboxProvider)
        checkout = provider.create_checkout(
            amount_ghs=PRO.price_ghs_month,
            plan_code=PRO.code,
            customer_email="x@example.com",
        )
        assert checkout.sandbox is True
        assert checkout.redirect_url.startswith("local://sandbox-checkout/")

    def test_hubtel_sandbox_requires_enable_and_credentials(self) -> None:

        disabled = Settings(environment="dev", payment_provider="hubtel-sandbox")
        with pytest.raises(ValueError, match="disabled until"):
            disabled.validate_runtime()
        partial = Settings(
            environment="dev",
            payment_provider="hubtel-sandbox",
            hubtel_sandbox_enabled=True,
        )
        with pytest.raises(ValueError, match="requires"):
            partial.validate_runtime()

    def test_unknown_payment_provider_refused(self) -> None:
        from lightworld_ai.billing.providers import build_payment_provider

        with pytest.raises(ValueError, match="unknown payment provider"):
            build_payment_provider(
                Settings(environment="dev", payment_provider="mystery")
            )

    def test_webhook_hmac_verification(self) -> None:
        from lightworld_ai.billing.providers import HubtelSandboxProvider

        provider = HubtelSandboxProvider("id", "secret-1")
        body = b'{"event": "payment.completed"}'
        good = provider.verify_webhook(
            raw_body=body, signature=webhook_signature("secret-1", body)
        )
        assert good.valid is True
        bad = provider.verify_webhook(
            raw_body=body, signature=webhook_signature("other", body)
        )
        assert bad.valid is False
        # hmac.compare_digest path equivalence.
        assert hmac.compare_digest(
            webhook_signature("secret-1", body),
            hmac.new(b"secret-1", body, hashlib.sha256).hexdigest(),
        )


class TestMeteringAndQuota:
    async def test_chat_meters_usage(self, client: AsyncClient, app) -> None:
        from tests.test_api_chat_stream import _chat

        headers = await register_and_login(client, "meter-1@example.com")
        session_id = (
            await client.post("/api/v1/sessions", json={}, headers=headers)
        ).json()["session_id"]
        await _chat(client, headers, session_id, "cocoa throughput fixture")
        factory = app.state.session_factory
        tenant_id = _tenant_of(headers)
        async with factory() as db:
            used = await daily_usage_for(db, tenant_id)
        # metered exactly once
        assert used == 1

    async def test_quota_exhaustion_blocks_new_messages(
        self, client: AsyncClient, app
    ) -> None:
        headers = await register_and_login(client, "quota-1@example.com")
        session_id = (
            await client.post("/api/v1/sessions", json={}, headers=headers)
        ).json()["session_id"]
        factory = app.state.session_factory
        tenant_id = _tenant_of(headers)
        async with factory() as db:
            # Exhaust the free quota directly through the metering service.
            for _ in range(DEFAULT_PLAN.daily_chat_messages):
                await meter(db, tenant_id=tenant_id, user_id="u", kind=USAGE_CHAT_MESSAGE)
            await db.commit()

        response = await client.post(
            "/api/v1/chat",
            json={"session_id": session_id, "message": "another question"},
            headers=headers,
        )
        assert response.status_code == 429, response.text
        assert "quota exhausted" in response.json()["detail"]
        # Nothing was metered for the refused message.
        async with factory() as db:
            used = await daily_usage_for(db, tenant_id)
        assert used == DEFAULT_PLAN.daily_chat_messages

    async def test_plan_upgrade_lifts_quota(self, client: AsyncClient, app) -> None:
        headers = await register_and_login(client, "quota-2@example.com")
        session_id = (
            await client.post("/api/v1/sessions", json={}, headers=headers)
        ).json()["session_id"]
        factory = app.state.session_factory
        tenant_id = _tenant_of(headers)
        async with factory() as db:
            for _ in range(DEFAULT_PLAN.daily_chat_messages):
                await meter(db, tenant_id=tenant_id, user_id="u", kind=USAGE_CHAT_MESSAGE)
            await db.commit()

        blocked = await client.post(
            "/api/v1/chat",
            json={"session_id": session_id, "message": "blocked question"},
            headers=headers,
        )
        assert blocked.status_code == 429

        subscribe_response = await client.post(
            "/api/v1/billing/subscribe",
            json={"plan_code": PRO.code},
            headers=headers,
        )
        assert subscribe_response.status_code == 200
        reference = subscribe_response.json()["transaction"]["reference"]
        confirm = await client.post(
            f"/api/v1/billing/checkout/{reference}/confirm", headers=headers
        )
        assert confirm.status_code == 200

        allowed = await client.post(
            "/api/v1/chat",
            json={"session_id": session_id, "message": "cocoa throughput fixture"},
            headers=headers,
        )
        assert allowed.status_code == 200


class TestAdminMetrics:
    async def test_metrics_are_aggregate_and_admin_only(
        self, client: AsyncClient, app
    ) -> None:
        headers = await register_and_login(client, "metrics-1@example.com")
        forbidden = await client.get("/api/v1/admin/metrics", headers=headers)
        assert forbidden.status_code == 403

        factory = app.state.session_factory
        async with factory() as session:
            from sqlalchemy import select as _select

            from lightworld_ai.models import UserModel

            user = (
                await session.execute(
                    _select(UserModel).where(UserModel.email == "metrics-1@example.com")
                )
            ).scalar_one()
            user.role = "platform_admin"
            session.add(user)
            await session.commit()

        admin_login = await client.post(
            "/api/v1/auth/login",
            json={"email": "metrics-1@example.com", "password": "Password123!"},
        )
        admin_headers = {"Authorization": f"Bearer {admin_login.json()['access_token']}"}
        response = await client.get("/api/v1/admin/metrics", headers=admin_headers)
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["users"] >= 1
        assert body["tenants"] >= 1
        assert "sources_by_status" in body
        assert "ingestion_events" in body


def _tenant_of(headers: dict) -> str:
    """Extract the tenant id from a JWT header (test helper)."""
    import base64
    import json

    token = headers["Authorization"].removeprefix("Bearer ")
    payload = token.split(".")[1]
    padded = payload + "=" * (-len(payload) % 4)
    claims = json.loads(base64.urlsafe_b64decode(padded))
    return claims["tid"]
