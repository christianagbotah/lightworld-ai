"""Sandbox entitlement and recovery release guards."""
from datetime import UTC, datetime, timedelta

from httpx import AsyncClient
from sqlalchemy import select
from tests.conftest import register_and_login

from lightworld_ai.billing.plans import DEFAULT_PLAN, PRO
from lightworld_ai.models import SubscriptionModel, UserModel


async def test_production_does_not_grant_sandbox_entitlements(client: AsyncClient, app) -> None:
    headers = await register_and_login(client, "release-billing@example.com")
    path = "/api/v1/billing/subscribe"
    response = await client.post(path, headers=headers, json={"plan_code": PRO.code})
    assert response.status_code == 200
    app.state.settings.environment = "production"
    try:
        state = await client.get("/api/v1/billing/subscription", headers=headers)
        assert state.json()["usage"]["quota"] == DEFAULT_PLAN.daily_chat_messages
        response = await client.post(path, headers=headers, json={"plan_code": PRO.code})
        assert response.status_code == 503
    finally:
        app.state.settings.environment = "dev"


async def test_expired_subscription_does_not_grant_quota(client: AsyncClient, app) -> None:
    headers = await register_and_login(client, "release-expiry@example.com")
    response = await client.post(
        "/api/v1/billing/subscribe", headers=headers, json={"plan_code": PRO.code}
    )
    assert response.status_code == 200
    async with app.state.session_factory() as db:
        row = (await db.execute(select(SubscriptionModel))).scalar_one()
        row.current_period_end = datetime.now(UTC) - timedelta(days=1)
        await db.commit()
    response = await client.get("/api/v1/billing/subscription", headers=headers)
    assert response.json()["usage"]["quota"] == DEFAULT_PLAN.daily_chat_messages


async def test_member_cannot_change_subscription(client: AsyncClient, app) -> None:
    headers = await register_and_login(client, "release-member@example.com")
    async with app.state.session_factory() as db:
        user = (
            await db.execute(
                select(UserModel).where(UserModel.email == "release-member@example.com")
            )
        ).scalar_one()
        user.role = "member"
        await db.commit()
    response = await client.post(
        "/api/v1/billing/subscribe", headers=headers, json={"plan_code": PRO.code}
    )
    assert response.status_code == 403
    assert (await client.post("/api/v1/billing/cancel", headers=headers)).status_code == 403


async def test_development_recovery_disabled_outside_dev(client: AsyncClient, app) -> None:
    await register_and_login(client, "release-recovery@example.com")
    for environment in ("staging", "production"):
        app.state.settings.environment = environment
        try:
            response = await client.post(
                "/api/v1/auth/recovery/request", json={"email": "release-recovery@example.com"}
            )
            assert response.status_code == 503
            response = await client.post(
                "/api/v1/auth/recovery/reset",
                json={"token": "x" * 32, "new_password": "ChangedPassword123!"},
            )
            assert response.status_code == 503
        finally:
            app.state.settings.environment = "dev"


async def test_cross_origin_profile_patch_is_allowed(client: AsyncClient) -> None:
    response = await client.options(
        "/api/v1/auth/me",
        headers={
            "Origin": "http://localhost:3000",
            "Access-Control-Request-Method": "PATCH",
            "Access-Control-Request-Headers": "authorization,content-type",
        },
    )
    assert response.status_code == 200
    assert "PATCH" in response.headers["access-control-allow-methods"]
