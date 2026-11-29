"""DIRECTIVE 005 Task 4: local open-weight inference gateway regressions.

All HTTP is genuine over the loopback socket: a minimal asyncio TCP server
speaks enough HTTP/1.1 for /v1/models, /v1/chat/completions (SSE) and /jobs,
so the gateway's live verification and streaming behave exactly as against
a real local model server (no mocks of the client stack).

Covers:
  * served-model verification (matching identity, mismatching identity,
    unreachable endpoint, empty model list);
  * the attestation tuple (identity / artifact hash / tokenizer revision /
    version) and the DIRECTIVE 004-A runtime binding against a model record;
  * SSE streaming through generate() (deltas + citations + done, provider
    never self-declares grounding);
  * build gates in gateway/registry.py (missing config, unverified, full
    config builds the local gateway);
  * the POST /admin/research/inference/verify route (success, mismatch,
    audit events);
  * the POST /admin/research/training/execute route (fail-closed refusal
    without a configured runtime, audited; submission when configured).
"""
from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass, field

import pytest
from sqlalchemy import select

from lightworld_ai.config import Settings
from lightworld_ai.gateway.local import LocalGatewayError, LocalOpenWeightGateway
from lightworld_ai.gateway.registry import build_chat_provider
from lightworld_ai.knowledge.retrieval import HybridRetriever
from lightworld_ai.models import (
    AuditEventModel,
    DatasetModel,
    ModelRecordModel,
    UserModel,
)

_HEX64 = "a" * 64


@dataclass
class FakeModelServer:
    """Minimal asyncio HTTP/1.1 server for OpenAI-compatible endpoints."""

    served_models: list[str]
    chat_model: str = ""
    chat_chunks: list[str] = field(default_factory=list)
    jobs: list = field(default_factory=list)
    port: int = 0
    url: str = ""

    async def start(self) -> None:
        self._server = await asyncio.start_server(
            self._handle, "127.0.0.1", self.port
        )
        self.port = self._server.sockets[0].getsockname()[1]
        self.url = f"http://127.0.0.1:{self.port}"

    async def stop(self) -> None:
        self._server.close()
        await self._server.wait_closed()

    async def _handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        request_line = await reader.readline()
        headers: dict[str, str] = {}
        while True:
            line = await reader.readline()
            if line in (b"\r\n", b"\n", b""):
                break
            key, _, value = line.decode().partition(":")
            headers[key.strip().lower()] = value.strip()
        body = b""
        if "content-length" in headers:
            length = int(headers["content-length"])
            body = await reader.readexactly(length)
        target = request_line.decode().split(" ")[1] if request_line else "/"

        if target == "/v1/models":
            payload = {"data": [{"id": m} for m in self.served_models]}
            await self._respond(writer, 200, payload)
        elif target == "/v1/chat/completions":
            request = json.loads(body) if body else {}
            self.chat_model = request.get("model", "")
            lines = ["data: " + json.dumps(
                {"choices": [{"delta": {"content": chunk}}]}
            ) for chunk in self.chat_chunks]
            lines.append("data: [DONE]")
            raw = "\n".join(lines) + "\n"
            writer.write(
                b"HTTP/1.1 200 OK\r\n"
                b"Content-Type: text/event-stream\r\n"
                + f"Content-Length: {len(raw)}\r\n".encode()
                + b"Connection: close\r\n\r\n"
                + raw.encode()
            )
            await writer.drain()
        elif target == "/jobs":
            self.jobs.append(json.loads(body) if body else {})
            await self._respond(writer, 200, {"job_id": "job-1"})
        else:
            await self._respond(writer, 404, {"error": "not found"})
        writer.close()
        await writer.wait_closed()

    async def _respond(self, writer: asyncio.StreamWriter, code: int, payload: dict) -> None:
        raw = json.dumps(payload).encode()
        writer.write(
            f"HTTP/1.1 {code} OK\r\n".encode()
            + b"Content-Type: application/json\r\n"
            + f"Content-Length: {len(raw)}\r\n".encode()
            + b"Connection: close\r\n\r\n"
            + raw
        )
        await writer.drain()


def _gateway(endpoint: str, identity: str = "qwen-2.5-7b-instruct") -> LocalOpenWeightGateway:
    return LocalOpenWeightGateway(
        endpoint=endpoint,
        model_identity=identity,
        model_version="v1",
        artifact_sha256=_HEX64,
        tokenizer_revision="tok-7",
        runtime_config_sha256="cfg-9",
    )


class TestServedModelVerification:
    async def test_matching_identity_verifies(self) -> None:
        server = FakeModelServer(served_models=["qwen-2.5-7b-instruct"])
        await server.start()
        try:
            gateway = _gateway(server.url)
            served = await gateway.verify_served_model()
            assert served == "qwen-2.5-7b-instruct"
            attestation = gateway.attestation()
            assert attestation.identity == "qwen-2.5-7b-instruct"
            assert attestation.implementation_sha256 == _HEX64
            assert attestation.tokenizer == "tok-7"
            assert attestation.kind == "local-open-weight"
        finally:
            await server.stop()

    async def test_alias_identity_verifies(self) -> None:
        server = FakeModelServer(served_models=["Qwen/Qwen2.5-7B-Instruct"])
        await server.start()
        try:
            gateway = LocalOpenWeightGateway(
                endpoint=server.url,
                model_identity="lumi-local-7b",
                model_version="v1",
                artifact_sha256=_HEX64,
                tokenizer_revision="tok-7",
                runtime_config_sha256="cfg-9",
                served_model_alias="Qwen/Qwen2.5-7B-Instruct",
            )
            served = await gateway.verify_served_model()
            assert served == "Qwen/Qwen2.5-7B-Instruct"
            # The BINDING identity stays the registry identity.
            assert gateway.attestation().identity == "lumi-local-7b"
        finally:
            await server.stop()

    async def test_mismatching_identity_refuses(self) -> None:
        server = FakeModelServer(served_models=["llama-3-8b"])
        await server.start()
        try:
            with pytest.raises(LocalGatewayError, match="not among them"):
                await _gateway(server.url).verify_served_model()
        finally:
            await server.stop()

    async def test_unreachable_endpoint_refuses(self) -> None:
        with pytest.raises(LocalGatewayError, match="could not be queried"):
            await _gateway("http://127.0.0.1:1").verify_served_model()

    async def test_empty_model_list_refuses(self) -> None:
        server = FakeModelServer(served_models=[])
        await server.start()
        try:
            with pytest.raises(LocalGatewayError, match="no served model"):
                await _gateway(server.url).verify_served_model()
        finally:
            await server.stop()


class TestGatewayBindingToModelRecord:
    async def test_attestation_binds_to_a_matching_model_record(self) -> None:
        from lightworld_ai.models import ModelRecordModel
        from lightworld_ai.research.binding import verify_runtime_binding

        server = FakeModelServer(served_models=["qwen-2.5-7b-instruct"])
        await server.start()
        try:
            gateway = _gateway(server.url)
            await gateway.verify_served_model()
            record = ModelRecordModel(
                model_id="qwen-7b",
                name="Qwen 2.5 7B Instruct",
                family="qwen2.5",
                weights_source="open-weights-upstream",
                license_reference="Apache-2.0",
                version="v1",
                artifact_sha256=_HEX64,
                parameters={
                    "runtime_identity": "qwen-2.5-7b-instruct",
                    "tokenizer_revision": "tok-7",
                    "runtime_config_sha256": "cfg-9",
                },
            )
            verify_runtime_binding(record, gateway.attestation())
        finally:
            await server.stop()

    async def test_different_artifact_fails_binding(self) -> None:
        from lightworld_ai.models import ModelRecordModel
        from lightworld_ai.research.binding import BindingError, verify_runtime_binding

        server = FakeModelServer(served_models=["qwen-2.5-7b-instruct"])
        await server.start()
        try:
            gateway = _gateway(server.url)
            record = ModelRecordModel(
                model_id="qwen-7b",
                name="Qwen 2.5 7B Instruct",
                family="qwen2.5",
                weights_source="open-weights-upstream",
                license_reference="Apache-2.0",
                version="v1",
                artifact_sha256="b" * 64,
                parameters={"runtime_identity": "qwen-2.5-7b-instruct"},
            )
            with pytest.raises(BindingError):
                verify_runtime_binding(record, gateway.attestation())
        finally:
            await server.stop()


class TestGatewayStreaming:
    async def test_generate_streams_and_never_self_declares_grounded(self) -> None:
        from tests.conftest import make_app_session

        chunks = ["Based ", "on approved ", "sources only. "]
        server = FakeModelServer(
            served_models=["qwen-2.5-7b-instruct"], chat_chunks=chunks
        )
        await server.start()
        try:
            async with make_app_session() as (_app, session):
                retriever = HybridRetriever()
                context, _ = await retriever.retrieve(
                    session, "cocoa throughput fixture"
                )
                assert context, "fixtures must provide retrieval context"

                gateway = _gateway(server.url)
                events = []
                async for event in gateway.generate(
                    question="cocoa throughput fixture",
                    context=context,
                    history=[],
                ):
                    events.append(event)
                kinds = [type(e).__name__ for e in events]
                assert "DeltaEvent" in kinds
                done = [e for e in events if type(e).__name__ == "DoneEvent"][0]
                assert done.grounded is False
                assert done.provider == "local-open-weight"
                assert "".join(
                    e.content for e in events if type(e).__name__ == "DeltaEvent"
                ) == done.content
                assert done.content == "Based on approved sources only. "
                # The request targeted the verified served identity.
                assert server.chat_model == "qwen-2.5-7b-instruct"
                # Citations reference the retrieved approved passages.
                assert done.citations
                assert done.citations[0].source_id == context[0].source_id
        finally:
            await server.stop()


class TestBuildGates:
    def test_missing_configuration_is_refused(self) -> None:
        settings = Settings(environment="dev", chat_provider="local-open-weight")
        with pytest.raises(ValueError, match="local-open-weight requires"):
            settings.validate_runtime()

    def test_unverified_inference_is_refused(self) -> None:
        settings = Settings(
            environment="dev",
            chat_provider="local-open-weight",
            local_inference_url="http://localhost:8080",
            local_model_identity="qwen-2.5-7b-instruct",
            local_model_version="v1",
            local_model_artifact_sha256=_HEX64,
            local_tokenizer_revision="tok-7",
            local_runtime_config_sha256="cfg-9",
        )
        with pytest.raises(ValueError, match=r"independently verified|"
                                     r"LIGHTWORLD_EXTERNAL_INFERENCE_VERIFIED"):
            settings.validate_runtime()

    def test_full_verified_configuration_builds_the_gateway(self) -> None:
        settings = Settings(
            environment="dev",
            chat_provider="local-open-weight",
            local_inference_url="http://localhost:8080",
            local_model_identity="qwen-2.5-7b-instruct",
            local_model_version="v1",
            local_model_artifact_sha256=_HEX64,
            local_tokenizer_revision="tok-7",
            local_runtime_config_sha256="cfg-9",
            external_inference_verified=True,
        )
        settings.validate_runtime()
        provider = build_chat_provider(settings)
        assert isinstance(provider, LocalOpenWeightGateway)
        assert provider.binding_tuple()["endpoint"] == "http://localhost:8080"

    def test_default_stays_deterministic(self) -> None:
        provider = build_chat_provider(Settings(environment="dev"))
        assert provider.name == "deterministic-v1"




def _model_record(model_id: str = "qwen-7b") -> ModelRecordModel:
    return ModelRecordModel(
        model_id=model_id,
        name="Qwen 2.5 7B Instruct",
        family="qwen2.5",
        weights_source="open-weights-upstream",
        license_reference="Apache-2.0",
        version="v1",
        artifact_sha256=_HEX64,
        parameters={
            "runtime_identity": "qwen-2.5-7b-instruct",
            "tokenizer_revision": "tok-7",
            "runtime_config_sha256": "cfg-9",
        },
    )


async def _promote_and_login(app, session, client, email: str) -> dict:
    """Promote the user to platform admin through the session; return headers."""
    from sqlalchemy import select

    result = await session.execute(select(UserModel).where(UserModel.email == email))
    user = result.scalar_one()
    user.role = "platform_admin"
    session.add(user)
    await session.commit()
    login = await client.post(
        "/api/v1/auth/login", json={"email": email, "password": "Password123!"}
    )
    return {"Authorization": f"Bearer {login.json()['access_token']}"}


class TestInferenceVerifyRoute:
    async def test_verify_route_success(self) -> None:
        from httpx import ASGITransport, AsyncClient
        from tests.conftest import make_app_session, register_and_login

        server = FakeModelServer(served_models=["qwen-2.5-7b-instruct"])
        await server.start()
        try:
            async with make_app_session() as (app, session):
                session.add(_model_record())
                await session.commit()

                transport = ASGITransport(app=app)
                async with AsyncClient(
                    transport=transport, base_url="http://testserver"
                ) as client:
                    await register_and_login(client, "verify-admin@example.com")
                    headers = await _promote_and_login(
                        app, session, client, "verify-admin@example.com"
                    )
                    response = await client.post(
                        "/api/v1/admin/research/inference/verify",
                        json={"model_id": "qwen-7b", "endpoint": server.url},
                        headers=headers,
                    )
                assert response.status_code == 200, response.text
                body = response.json()
                assert body["verified"] is True
                assert body["served_model"] == "qwen-2.5-7b-instruct"
                assert body["binding_ok"] is True
                assert body["attestation"]["identity"] == "qwen-2.5-7b-instruct"
                assert body["attestation"]["implementation_sha256"] == _HEX64

                # The verification attempt is audited.
                audits = (
                    await session.execute(
                        select(AuditEventModel).where(
                            AuditEventModel.action == "inference.verify.checked"
                        )
                    )
                ).scalars().all()
                assert audits and audits[-1].detail["operator"] == "verify-admin@example.com"
        finally:
            await server.stop()

    async def test_verify_route_reports_mismatch(self) -> None:
        from httpx import ASGITransport, AsyncClient
        from tests.conftest import make_app_session, register_and_login

        server = FakeModelServer(served_models=["llama-3-8b"])
        await server.start()
        try:
            async with make_app_session() as (app, session):
                session.add(_model_record())
                await session.commit()

                transport = ASGITransport(app=app)
                async with AsyncClient(
                    transport=transport, base_url="http://testserver"
                ) as client:
                    await register_and_login(client, "mismatch-admin@example.com")
                    headers = await _promote_and_login(
                        app, session, client, "mismatch-admin@example.com"
                    )
                    response = await client.post(
                        "/api/v1/admin/research/inference/verify",
                        json={"model_id": "qwen-7b", "endpoint": server.url},
                        headers=headers,
                    )
                assert response.status_code == 200, response.text
                body = response.json()
                assert body["verified"] is False
                assert "not among them" in body["reason"]

                audits = (
                    await session.execute(
                        select(AuditEventModel).where(
                            AuditEventModel.action == "inference.verify.failed"
                        )
                    )
                ).scalars().all()
                assert audits
        finally:
            await server.stop()

    async def test_verify_route_requires_admin(self) -> None:
        from httpx import ASGITransport, AsyncClient
        from tests.conftest import make_app_session, register_and_login

        async with make_app_session() as (app, session):
            session.add(_model_record())
            await session.commit()
            transport = ASGITransport(app=app)
            async with AsyncClient(
                transport=transport, base_url="http://testserver"
            ) as client:
                ordinary = await register_and_login(client, "plain-user@example.com")
                response = await client.post(
                    "/api/v1/admin/research/inference/verify",
                    json={"model_id": "qwen-7b", "endpoint": "http://127.0.0.1:9"},
                    headers=ordinary,
                )
            assert response.status_code == 403


class TestTrainingExecuteRoute:
    async def _setup(self, app, session):  # type: ignore[no-untyped-def]
        session.add(_model_record("train-model"))
        session.add(
            DatasetModel(
                dataset_id="train-dataset",
                name="Training dataset",
                version="v1",
                license_reference="CC-BY-4.0",
                permitted_uses=["training"],
                artifact_sha256=_HEX64,
                item_count=1,
                provenance={},
                synthetic=True,
                status="registered",
            )
        )
        await session.commit()

    async def test_refused_without_configured_runtime(self) -> None:
        from httpx import ASGITransport, AsyncClient
        from tests.conftest import make_app_session, register_and_login

        async with make_app_session() as (app, session):
            await self._setup(app, session)
            transport = ASGITransport(app=app)
            async with AsyncClient(
                transport=transport, base_url="http://testserver"
            ) as client:
                await register_and_login(client, "train-admin@example.com")
                headers = await _promote_and_login(
                    app, session, client, "train-admin@example.com"
                )
                # DIRECTIVE 006 Task 4: the platform-wide execution
                # authorization gate fires FIRST (no runtime is configured
                # either, but authorization is the outermost fail-closed
                # gate - no submission path is reachable without it).
                response = await client.post(
                    "/api/v1/admin/research/training/execute",
                    json={
                        "model_id": "train-model",
                        "dataset_id": "train-dataset",
                        "plan": {"method": "qlora", "r": "16"},
                        "authorized_by": "operator@lightworld.local",
                        "authorization_scope": "adapter-training:train-model:train-dataset",
                    },
                    headers=headers,
                )
            assert response.status_code == 200, response.text
            body = response.json()
            assert body["status"] == "refused"
            assert body["code"] == "training_manifest_rejected"
            assert any(
                "LIGHTWORLD_TRAINING_EXECUTION_AUTHORIZED" in reason
                for reason in body["reasons"]
            )
            assert "no training claim is made" in body["detail"].lower()

            audits = (
                await session.execute(
                    select(AuditEventModel).where(
                        AuditEventModel.action == "training.execute.refused"
                    )
                )
            ).scalars().all()
            assert audits and audits[-1].detail["operator"] == "train-admin@example.com"

    async def test_authorized_but_no_runtime_refused(self) -> None:
        """DIRECTIVE 006 Task 4: with execution authorized and the manifest
        valid, a MISSING runtime still refuses with no_local_training_runtime
        (the DIRECTIVE 005 refusal code and semantics preserved)."""
        from httpx import ASGITransport, AsyncClient
        from tests.conftest import make_app_session, register_and_login

        async with make_app_session() as (app, session):
            await self._setup(app, session)
            app.state.settings.training_execution_authorized = True
            transport = ASGITransport(app=app)
            async with AsyncClient(
                transport=transport, base_url="http://testserver"
            ) as client:
                await register_and_login(client, "train-admin2@example.com")
                headers = await _promote_and_login(
                    app, session, client, "train-admin2@example.com"
                )
                response = await client.post(
                    "/api/v1/admin/research/training/execute",
                    json={
                        "model_id": "train-model",
                        "dataset_id": "train-dataset",
                        "plan": {"method": "qlora", "r": "16"},
                        "authorized_by": "operator@lightworld.local",
                        "authorization_scope": "adapter-training:train-model:train-dataset",
                    },
                    headers=headers,
                )
            assert response.status_code == 200, response.text
            body = response.json()
            assert body["status"] == "refused"
            assert body["code"] == "no_local_training_runtime"
            assert "No training claim is made" in body["detail"]

    async def test_submitted_with_configured_runtime(self) -> None:
        from httpx import ASGITransport, AsyncClient
        from tests.conftest import make_app_session, register_and_login

        server = FakeModelServer(served_models=[])
        await server.start()
        try:
            async with make_app_session() as (app, session):
                await self._setup(app, session)
                # Configure the training runtime on the live app settings.
                app.state.settings.local_training_url = server.url
                # DIRECTIVE 006 Task 4: explicit execution authorization.
                app.state.settings.training_execution_authorized = True
                transport = ASGITransport(app=app)
                async with AsyncClient(
                    transport=transport, base_url="http://testserver"
                ) as client:
                    await register_and_login(client, "submit-admin@example.com")
                    headers = await _promote_and_login(
                        app, session, client, "submit-admin@example.com"
                    )
                    response = await client.post(
                        "/api/v1/admin/research/training/execute",
                        json={
                            "model_id": "train-model",
                            "dataset_id": "train-dataset",
                            "plan": {"method": "qlora", "r": "16"},
                            "max_gpu_hours": 4,
                            "max_memory_gb": 64,
                            "authorized_by": "operator@lightworld.local",
                            "authorization_scope": "adapter-training:train-model:train-dataset",
                            "authorization_note": "approved research run",
                        },
                        headers=headers,
                    )
                assert response.status_code == 200, response.text
                body = response.json()
                assert body["status"] == "submitted"
                assert body["job"]["job_id"] == "job-1"
                # The manifest reached the training runtime bound to the model.
                assert server.jobs and server.jobs[0]["model_id"] == "train-model"
                assert server.jobs[0]["model_artifact_sha256"] == _HEX64
                # The validated manifest + its reproducible hash travelled
                # with the job (the runtime cannot silently widen it).
                assert "manifest_sha256" in server.jobs[0]
                assert server.jobs[0]["manifest"]["authorization"][
                    "authorized_by"
                ] == "operator@lightworld.local"

                audits = (
                    await session.execute(
                        select(AuditEventModel).where(
                            AuditEventModel.action == "training.execute.submitted"
                        )
                    )
                ).scalars().all()
                assert audits
        finally:
            await server.stop()

    async def test_dataset_without_training_rights_is_refused(self) -> None:
        from httpx import ASGITransport, AsyncClient
        from tests.conftest import make_app_session, register_and_login

        async with make_app_session() as (app, session):
            session.add(_model_record("train-model-2"))
            session.add(
                DatasetModel(
                    dataset_id="retrieval-only-dataset",
                    name="Retrieval only dataset",
                    version="v1",
                    license_reference="reference",
                    permitted_uses=["retrieval"],
                    artifact_sha256=_HEX64,
                    item_count=1,
                    provenance={},
                    synthetic=True,
                    status="registered",
                )
            )
            await session.commit()
            transport = ASGITransport(app=app)
            async with AsyncClient(
                transport=transport, base_url="http://testserver"
            ) as client:
                await register_and_login(client, "rights-admin@example.com")
                headers = await _promote_and_login(
                    app, session, client, "rights-admin@example.com"
                )
                response = await client.post(
                    "/api/v1/admin/research/training/execute",
                    json={
                        "model_id": "train-model-2",
                        "dataset_id": "retrieval-only-dataset",
                        "plan": {"method": "lora", "r": "8"},
                        "authorized_by": "operator@lightworld.local",
                        "authorization_scope": "adapter-training:train-model-2",
                    },
                    headers=headers,
                )
            assert response.status_code == 400
            assert "does not permit training" in response.json()["detail"]
