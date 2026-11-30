"""DIRECTIVE 010 Task 6: user feedback + incident reporting journey.

Contract under test:
* authenticated submissions (201) with kind/category/severity validation;
* incidents are severity-tagged; feature requests can NEVER be incidents;
* users see ONLY their own submissions (cross-user isolation);
* the platform-admin triage view sees ALL tenants and can transition
  status with an audited admin response;
* non-admins CANNOT access the triage view or mutate status;
* every transition is audited.
"""
from __future__ import annotations


async def test_feedback_submission_and_triage_journey(app, client, platform_admin_headers) -> None:  # type: ignore[no-untyped-def]
    # two ordinary users from DIFFERENT tenants
    user_a = await client.post(
        "/api/v1/auth/register",
        json={
            "email": "fb-a@example.com",
            "password": "Password123!",
            "display_name": "User A",
        },
    )
    assert user_a.status_code == 201
    login_a = await client.post(
        "/api/v1/auth/login",
        json={"email": "fb-a@example.com", "password": "Password123!"},
    )
    headers_a = {"Authorization": f"Bearer {login_a.json()['access_token']}"}

    user_b = await client.post(
        "/api/v1/auth/register",
        json={
            "email": "fb-b@example.com",
            "password": "Password123!",
            "display_name": "User B",
        },
    )
    assert user_b.status_code == 201
    login_b = await client.post(
        "/api/v1/auth/login",
        json={"email": "fb-b@example.com", "password": "Password123!"},
    )
    headers_b = {"Authorization": f"Bearer {login_b.json()['access_token']}"}

    # 1. user A submits FEEDBACK (feature request)
    created = await client.post(
        "/api/v1/feedback",
        json={
            "kind": "feedback",
            "category": "feature",
            "message": "Please add a light theme to the workspace.",
        },
        headers=headers_a,
    )
    assert created.status_code == 201, created.text
    feedback = created.json()
    assert feedback["status"] == "open"
    assert feedback["severity"] == "normal"

    # 2. user B submits an INCIDENT (critical severity allowed)
    incident = await client.post(
        "/api/v1/feedback",
        json={
            "kind": "incident",
            "category": "performance",
            "severity": "critical",
            "message": "Streaming answers stall after 30 seconds on mobile.",
        },
        headers=headers_b,
    )
    assert incident.status_code == 201, incident.text
    assert incident.json()["severity"] == "critical"

    # 3. validation: feature requests can NEVER be incidents
    rejected = await client.post(
        "/api/v1/feedback",
        json={
            "kind": "incident",
            "category": "feature",
            "message": "This should be refused outright.",
        },
        headers=headers_a,
    )
    assert rejected.status_code == 422
    unknown = await client.post(
        "/api/v1/feedback",
        json={"kind": "feedback", "category": "chaos", "message": "unknown category"},
        headers=headers_a,
    )
    assert unknown.status_code == 422

    # 4. isolation: user A sees ONLY their own submission
    mine = await client.get("/api/v1/feedback", headers=headers_a)
    assert mine.status_code == 200
    mine_ids = [row["id"] for row in mine.json()]
    assert feedback["id"] in mine_ids
    assert incident.json()["id"] not in mine_ids

    # 5. non-admins cannot triage
    forbidden_list = await client.get("/api/v1/feedback/tenant", headers=headers_a)
    assert forbidden_list.status_code == 403
    forbidden_patch = await client.patch(
        f"/api/v1/feedback/{feedback['id']}/status",
        json={"status": "resolved"},
        headers=headers_a,
    )
    assert forbidden_patch.status_code == 403

    # 6. platform admin sees ALL tenants' records
    triage = await client.get("/api/v1/feedback/tenant", headers=platform_admin_headers)
    assert triage.status_code == 200
    triage_ids = {row["id"] for row in triage.json()}
    assert feedback["id"] in triage_ids
    assert incident.json()["id"] in triage_ids

    # 7. admin acknowledges the incident with a response (audited)
    updated = await client.patch(
        f"/api/v1/feedback/{incident.json()['id']}/status",
        json={
            "status": "acknowledged",
            "admin_response": "Investigating; follow-up within 48h.",
        },
        headers=platform_admin_headers,
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["status"] == "acknowledged"
    assert updated.json()["admin_response"]

    # 8. the submitting user can see the admin response
    mine_b = await client.get("/api/v1/feedback", headers=headers_b)
    row = next(r for r in mine_b.json() if r["id"] == incident.json()["id"])
    assert row["status"] == "acknowledged"
    assert row["admin_response"] == "Investigating; follow-up within 48h."

    # 9. every mutation is audited
    async with app.state.session_factory() as session:
        from sqlalchemy import select

        from lightworld_ai.models import AuditEventModel

        actions = (
            (
                await session.execute(
                    select(AuditEventModel.action).where(
                        AuditEventModel.action.in_(
                            ["feedback.submitted", "feedback.status_updated"]
                        )
                    )
                )
            )
            .scalars()
            .all()
        )
        assert actions.count("feedback.submitted") == 2
        assert actions.count("feedback.status_updated") == 1


async def test_feedback_requires_authentication(app, client) -> None:  # type: ignore[no-untyped-def]
    refused = await client.post(
        "/api/v1/feedback",
        json={
            "kind": "incident",
            "category": "bug",
            "message": "Anonymous incident injection attempt.",
            "severity": "critical",
        },
    )
    assert refused.status_code == 401
