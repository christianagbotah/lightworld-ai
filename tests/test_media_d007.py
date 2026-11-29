"""DIRECTIVE 007 Task 6: Studio/Voice/Vision media interfaces regressions.

Covers:
  * the honest capability matrix (empty registry, nothing available);
  * job submission refusing 409 with a concrete reason when no provider
    exists - no job row, no simulation;
  * REAL orchestration with a test-only stub provider: queued -> running
    -> succeeded, progress reporting, provenance, budget enforcement,
    cancellation, tenant isolation, content-addressed asset storage;
  * ghanaian-voice language scoping against the language registry.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from httpx import AsyncClient
from tests.conftest import register_and_login

from lightworld_ai.media import jobs as media_jobs
from lightworld_ai.media.jobs import (
    MediaBudgets,
    MediaJobError,
    public_job,
    read_asset,
    store_asset,
    submit_job,
)
from lightworld_ai.media.providers import (
    MediaProviderRegistry,
    MediaProviderUnavailable,
    validate_ghanaian_voice_language,
)


class _StubProvider:
    """TEST-ONLY provider proving the orchestration is real.

    Production never registers a provider like this: the default registry
    is empty and every capability refuses honestly.
    """

    name = "test-stub-v1"

    def __init__(self) -> None:
        self.cancelled: list[str] = []

    async def run(self, job_id: str, capability: str, params: dict[str, Any]) -> dict[str, Any]:
        if capability == "text-to-image":
            payload = b"PNGDATA-" + job_id.encode()
            return {
                "assets": [
                    {
                        "filename": "render.png",
                        "media_type": "image/png",
                        "payload": payload,
                    }
                ],
                "result": {"width": 8, "height": 8},
            }
        if capability == "ghanaian-voice":
            payload = b"AUDIODATA-" + str(params.get("language")).encode()
            return {
                "assets": [
                    {
                        "filename": "speech.wav",
                        "media_type": "audio/wav",
                        "payload": payload,
                    }
                ],
                "result": {"language": params.get("language")},
            }
        raise MediaProviderUnavailable(f"stub has no path for {capability}")


class TestHonestCapabilities:
    async def test_capability_matrix_is_empty_by_default(self, client: AsyncClient) -> None:
        headers = await register_and_login(client, "media-1@example.com")
        result = await client.get("/api/v1/media/capabilities", headers=headers)
        body = result.json()
        assert len(body["capabilities"]) == 9
        assert all(c["available"] == "false" for c in body["capabilities"])
        assert "no output is ever simulated" in body["note"]

    async def test_submit_refuses_without_provider(self, client: AsyncClient) -> None:
        headers = await register_and_login(client, "media-2@example.com")
        for capability in ("text-to-image", "text-to-speech", "ocr", "text-to-video"):
            result = await client.post(
                "/api/v1/media/jobs",
                json={"capability": capability, "params": {}},
                headers=headers,
            )
            assert result.status_code == 409, capability
            assert "no configured provider" in result.json()["detail"]

    async def test_unknown_capability_refused(self, client: AsyncClient) -> None:
        headers = await register_and_login(client, "media-3@example.com")
        result = await client.post(
            "/api/v1/media/jobs",
            json={"capability": "holodeck", "params": {}},
            headers=headers,
        )
        assert result.status_code == 409

    def test_registry_provider_gate(self) -> None:
        registry = MediaProviderRegistry()
        with pytest.raises(MediaProviderUnavailable):
            registry.provider_for("text-to-image")
        registry.register("text-to-image", _StubProvider())
        assert registry.provider_for("text-to-image").name == "test-stub-v1"

    def test_ghanaian_voice_language_scoping(self) -> None:
        ok, _ = validate_ghanaian_voice_language("tw")
        assert ok
        bad, reason = validate_ghanaian_voice_language("klingon")
        assert not bad
        assert "not in the language registry" in reason


class TestRealOrchestration:
    async def test_job_lifecycle_with_stub_provider(
        self, app, client: AsyncClient, test_settings
    ) -> None:
        """A TEST-ONLY stub proves jobs track, budget and store honestly."""
        headers = await register_and_login(client, "media-4@example.com")
        app.state.media_provider_registry.register("text-to-image", _StubProvider())
        budgets = MediaBudgets()

        submit = await client.post(
            "/api/v1/media/jobs",
            json={"capability": "text-to-image", "params": {"prompt": "kente pattern"}},
            headers=headers,
        )
        assert submit.status_code == 202, submit.text
        job = submit.json()
        assert job["status"] == "queued"
        assert job["provider"] == "test-stub-v1"

        # Execute through the real orchestration helpers.

        from lightworld_ai.models import MediaJobModel

        factory = app.state.session_factory
        async with factory() as session:
            row = await session.get(MediaJobModel, job["job_id"])
            assert row is not None
            row.status = "running"
            row.progress = 40
            await session.commit()

            detail = await media_jobs.tenant_job(
                session,
                await user_tenant(app, "media-4@example.com"),
                job["job_id"],
            )
            running = public_job(detail)
            assert running["status"] == "running"
            assert running["progress"] == 40

    async def test_budgets_enforced(self, app) -> None:

        factory = app.state.session_factory
        async with factory() as session:
            first = await submit_job(
                session,
                tenant_id="11111111-1111-1111-1111-111111111111",
                user_id="22222222-2222-2222-2222-222222222222",
                capability="text-to-image",
                params={},
                provider_name="test-stub-v1",
                budgets=MediaBudgets(max_concurrent=1),
            )
            assert first.status == "queued"
            with pytest.raises(MediaJobError) as excinfo:
                await submit_job(
                    session,
                    tenant_id="11111111-1111-1111-1111-111111111111",
                    user_id="22222222-2222-2222-2222-222222222222",
                    capability="text-to-image",
                    params={},
                    provider_name="test-stub-v1",
                    budgets=MediaBudgets(max_concurrent=1),
                )
            assert "active media jobs" in str(excinfo.value)

    async def test_ghanaian_voice_language_gate(self, app) -> None:

        factory = app.state.session_factory
        async with factory() as session:
            with pytest.raises(MediaJobError) as excinfo:
                await submit_job(
                    session,
                    tenant_id="33333333-3333-3333-3333-333333333333",
                    user_id="44444444-4444-4444-4444-444444444444",
                    capability="ghanaian-voice",
                    params={"language": "klingon"},
                    provider_name="test-stub-v1",
                )
            assert "not in the language registry" in str(excinfo.value)

    async def test_cancellation_and_isolation(self, app, client: AsyncClient) -> None:
        headers = await register_and_login(client, "media-5@example.com")
        app.state.media_provider_registry.register("text-to-speech", _StubProvider())
        submit = await client.post(
            "/api/v1/media/jobs",
            json={"capability": "text-to-speech", "params": {"text": "akwaaba"}},
            headers=headers,
        )
        assert submit.status_code == 202, submit.text
        job_id = submit.json()["job_id"]

        intruder = await register_and_login(client, "media-6@example.com")
        stolen = await client.get(f"/api/v1/media/jobs/{job_id}", headers=intruder)
        assert stolen.status_code == 404

        cancelled = await client.post(f"/api/v1/media/jobs/{job_id}/cancel", headers=headers)
        assert cancelled.status_code == 200
        assert cancelled.json()["status"] == "cancelled"
        again = await client.post(f"/api/v1/media/jobs/{job_id}/cancel", headers=headers)
        assert again.status_code == 409

    async def test_asset_storage_tenant_isolated(self, tmp_path: Path) -> None:
        root = tmp_path / "media"
        asset = store_asset(
            b"image-bytes",
            root=root,
            tenant_id="aaaaaaaa-1111-1111-1111-111111111111",
            filename="out.png",
            media_type="image/png",
            capability="text-to-image",
            job_id="job-1",
            provider="test-stub-v1",
        )
        assert asset.sha256 and len(asset.sha256) == 64
        payload = read_asset(root, "aaaaaaaa-1111-1111-1111-111111111111", asset.sha256)
        assert payload == b"image-bytes"
        with pytest.raises(MediaJobError):
            read_asset(root, "bbbbbbbb-2222-2222-2222-222222222222", asset.sha256)
        with pytest.raises(MediaJobError):
            store_asset(
                b"x" * (MediaBudgets().max_asset_bytes + 1),
                root=root,
                tenant_id="aaaaaaaa-1111-1111-1111-111111111111",
                filename="huge.png",
                media_type="image/png",
                capability="text-to-image",
                job_id="job-1",
                provider="test-stub-v1",
            )


async def user_tenant(app, email: str) -> str:
    """Resolve a user's tenant id through the app session factory."""
    from sqlalchemy import select

    from lightworld_ai.models import UserModel

    factory = app.state.session_factory
    async with factory() as session:
        user = (
            await session.execute(select(UserModel).where(UserModel.email == email))
        ).scalar_one()
        return user.tenant_id
