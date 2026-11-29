"""DIRECTIVE 006 Task 4: inference and training integrity regressions.

The core honesty rule under test: verification of a SERVED MODEL NAME can
NEVER be mistaken for independent verification of the WEIGHTS. Every claim
carries an explicit evidence tier (served-name / operator-attested /
independently-verified), computed - not asserted.

Covers:
  * reproducible runtime manifests (canonical JSON + recomputable sha256);
  * trusted manifest verification field-by-field against operator-provided
    expected values (mismatches reported, never silently accepted);
  * the two-tier gateway verification report (served-name check does not
    upgrade the weights tier; the honesty warning is computed);
  * tokenizer identity: live-verified when the server exposes it,
    manifest-attested otherwise, mismatch refused;
  * model-server authentication enforcement probe (anonymous rejected +
    credentialed accepted);
  * validated training manifests: binding mismatches, dataset permission
    re-check, resource caps and explicit execution authorization gates;
  * production promotion restrictions preserved (synthetic-only results
    can never promote; the promotion flag stays off by default).
"""
from __future__ import annotations

import pytest

from lightworld_ai.config import Settings
from lightworld_ai.gateway.local import LocalGatewayError, LocalOpenWeightGateway
from lightworld_ai.gateway.runtime_manifest import (
    EvidenceTier,
    build_runtime_manifest,
    reproduce_manifest_hash,
    verify_manifest_against_expected,
)
from lightworld_ai.research.training_manifest import (
    ExecutionAuthorization,
    ResourceLimits,
    TrainingManifest,
    validate_training_manifest,
)

_HEX = "ab" * 32
_HEX2 = "cd" * 32


# ---------------------------------------------------------------------------
# reproducible runtime manifests
# ---------------------------------------------------------------------------


class TestRuntimeManifest:
    def test_manifest_hash_is_reproducible(self) -> None:
        manifest = build_runtime_manifest(
            model_identity="Qwen/Qwen2.5-7B-Instruct",
            model_version="v1",
            artifact_sha256=_HEX,
            tokenizer_revision="main@abc123",
            tokenizer_sha256=_HEX2,
            runtime_config_sha256=_HEX,
            endpoint="http://127.0.0.1:8008",
        )
        assert reproduce_manifest_hash(manifest, manifest.manifest_sha256())
        # Field order must not matter (canonical JSON).
        other = build_runtime_manifest(
            endpoint="http://127.0.0.1:8008",
            runtime_config_sha256=_HEX,
            tokenizer_sha256=_HEX2,
            tokenizer_revision="main@abc123",
            artifact_sha256=_HEX.upper(),
            model_version="v1",
            model_identity="Qwen/Qwen2.5-7B-Instruct",
        )
        assert other.manifest_sha256() == manifest.manifest_sha256()

    def test_any_field_change_changes_the_hash(self) -> None:
        manifest = build_runtime_manifest(
            model_identity="m",
            model_version="v1",
            artifact_sha256=_HEX,
            tokenizer_revision="r1",
            runtime_config_sha256=_HEX2,
            endpoint="http://localhost",
        )
        base = manifest.manifest_sha256()
        changed = build_runtime_manifest(
            model_identity="m",
            model_version="v2",
            artifact_sha256=_HEX,
            tokenizer_revision="r1",
            runtime_config_sha256=_HEX2,
            endpoint="http://localhost",
        )
        assert changed.manifest_sha256() != base

    def test_malformed_hashes_are_refused(self) -> None:
        with pytest.raises(ValueError, match="artifact_sha256"):
            build_runtime_manifest(
                model_identity="m",
                model_version="v1",
                artifact_sha256="not-a-hash",
                tokenizer_revision="r",
                runtime_config_sha256=_HEX,
                endpoint="http://localhost",
            )
        with pytest.raises(ValueError, match="runtime_config_sha256"):
            build_runtime_manifest(
                model_identity="m",
                model_version="v1",
                artifact_sha256=_HEX,
                tokenizer_revision="r",
                runtime_config_sha256="zz" * 32,
                endpoint="http://localhost",
            )

    def test_verification_against_expected_reports_mismatches(self) -> None:
        expected = build_runtime_manifest(
            model_identity="m-expected",
            model_version="v1",
            artifact_sha256=_HEX,
            tokenizer_revision="rev-expected",
            tokenizer_sha256=_HEX2,
            runtime_config_sha256=_HEX,
            endpoint="http://localhost",
        )
        served = build_runtime_manifest(
            model_identity="m-served",
            model_version="v1",
            artifact_sha256=_HEX,
            tokenizer_revision="rev-served",
            tokenizer_sha256=_HEX2,
            runtime_config_sha256=_HEX,
            endpoint="http://localhost",
        )
        report = verify_manifest_against_expected(served, expected)
        assert report.model_identity == "m-served"
        identity_check = report.checks[0]
        assert identity_check.passed is False
        version_check = next(
            check for check in report.checks if "version" in check.claim
        )
        assert version_check.passed is True
        # The reproducibility check is always independently verifiable.
        reproducible = next(
            check for check in report.checks if "reproducible" in check.claim
        )
        assert reproducible.tier == EvidenceTier.INDEPENDENTLY_VERIFIED
        assert reproducible.passed is True


# ---------------------------------------------------------------------------
# two-tier gateway verification
# ---------------------------------------------------------------------------


def _gateway(**overrides: object) -> LocalOpenWeightGateway:
    kwargs: dict[str, object] = {
        "endpoint": "http://127.0.0.1:8008",
        "model_identity": "registry-model",
        "model_version": "v1",
        "artifact_sha256": _HEX,
        "tokenizer_revision": "tok-rev-1",
        "runtime_config_sha256": _HEX2,
        "served_model_alias": "served-alias",
    }
    kwargs.update(overrides)
    return LocalOpenWeightGateway(**kwargs)  # type: ignore[arg-type]


class TestTwoTierVerification:
    def test_served_name_check_never_upgrades_weights_tier(self) -> None:
        gateway = _gateway()
        # Simulate a successful served-name verification WITHOUT any weight
        # verification having happened.
        gateway._verified_identity = "served-alias"
        report = gateway.verification_report()
        summary = report.summary()
        assert summary["served_name_verified"] is True
        assert summary["weights_independently_verified"] is False
        assert summary["weights_evidence_tier"] == str(EvidenceTier.OPERATOR_ATTESTED)
        # The computed warning exists precisely to prevent the confusion.
        assert summary["warning"] is not None
        assert "NOT independent verification" in str(summary["warning"])

    def test_independently_verified_flag_upgrades_tier(self) -> None:
        gateway = _gateway(weights_independently_verified=True)
        gateway._verified_identity = "served-alias"
        summary = gateway.verification_report().summary()
        assert summary["weights_evidence_tier"] == str(
            EvidenceTier.INDEPENDENTLY_VERIFIED
        )
        assert summary["warning"] is None

    def test_weights_check_line_is_separate_from_name_check(self) -> None:
        gateway = _gateway()
        gateway._verified_identity = "served-alias"
        report = gateway.verification_report()
        claims = [check.claim for check in report.checks]
        assert any("served model name" in claim for claim in claims)
        assert any("weight artifact sha256" in claim for claim in claims)
        served_check = next(check for check in report.checks if "served" in check.claim)
        weights_check = next(
            check for check in report.checks if "weight artifact" in check.claim
        )
        assert served_check.tier == EvidenceTier.SERVED_NAME
        assert weights_check.tier == EvidenceTier.OPERATOR_ATTESTED

    def test_runtime_manifest_includes_reproducible_hash(self) -> None:
        gateway = _gateway(tokenizer_sha256=_HEX2)
        manifest = gateway.runtime_manifest()
        assert "manifest_sha256" in manifest
        rebuilt = build_runtime_manifest(
            model_identity=manifest["model_identity"],
            model_version=manifest["model_version"],
            artifact_sha256=manifest["artifact_sha256"],
            tokenizer_revision=manifest["tokenizer_revision"],
            tokenizer_sha256=manifest["tokenizer_sha256"],
            runtime_config_sha256=manifest["runtime_config_sha256"],
            endpoint=manifest["endpoint"],
            served_model_alias=manifest["served_model_alias"],
            server_authentication_required=bool(
                manifest["server_authentication_required"]
            ),
            weights_independently_verified=bool(
                manifest["weights_independently_verified"]
            ),
        )
        assert rebuilt.manifest_sha256() == manifest["manifest_sha256"]

    def test_settings_flag_is_off_by_default(self) -> None:
        assert Settings(environment="dev").weights_independently_verified is False


# ---------------------------------------------------------------------------
# tokenizer identity + server authentication (live probes)
# ---------------------------------------------------------------------------


class TestTokenizerAndServerAuth:
    async def test_tokenizer_identity_live_match(self) -> None:
        import json
        import threading
        from http.server import BaseHTTPRequestHandler, HTTPServer

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                auth = self.headers.get("Authorization", "")
                if not auth.startswith("Bearer op-key"):
                    self.send_response(401)
                    self.end_headers()
                    return
                if self.path == "/v1/tokenizer":
                    body = json.dumps({"revision": "tok-rev-1", "sha256": _HEX2}).encode()
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                elif self.path == "/v1/models":
                    body = json.dumps({"data": [{"id": "served-alias"}]}).encode()
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                else:
                    self.send_response(404)
                    self.end_headers()

            def log_message(self, *args: object) -> None:
                pass

        server = HTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        port = server.server_address[1]
        try:
            gateway = _gateway(
                endpoint=f"http://127.0.0.1:{port}",
                api_key="op-key",
                tokenizer_sha256=_HEX2,
            )
            enforced = await gateway.verify_server_authentication()
            assert enforced is True
            verified, _detail = await gateway.verify_tokenizer_identity()
            assert verified is True
            summary = gateway.verification_report().summary()
            assert summary["server_authentication_enforced"] is True
            assert summary["tokenizer_identity_verified_live"] is True
        finally:
            server.shutdown()
            thread.join(timeout=5)
            server.server_close()

    async def test_tokenizer_mismatch_refuses_to_serve(self) -> None:
        import json
        import threading
        from http.server import BaseHTTPRequestHandler, HTTPServer

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                body = json.dumps({"revision": "DIFFERENT", "sha256": "00" * 32}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args: object) -> None:
                pass

        server = HTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        port = server.server_address[1]
        try:
            gateway = _gateway(endpoint=f"http://127.0.0.1:{port}")
            with pytest.raises(LocalGatewayError, match="tokenizer identity"):
                await gateway.verify_tokenizer_identity()
        finally:
            server.shutdown()
            thread.join(timeout=5)
            server.server_close()

    async def test_tokenizer_absent_stays_manifest_attested(self) -> None:
        import json
        import threading
        from http.server import BaseHTTPRequestHandler, HTTPServer

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                body = json.dumps({"data": [{"id": "served-alias"}]}).encode()
                if self.path == "/v1/tokenizer":
                    self.send_response(404)
                else:
                    self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args: object) -> None:
                pass

        server = HTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        port = server.server_address[1]
        try:
            gateway = _gateway(endpoint=f"http://127.0.0.1:{port}")
            verified, detail = await gateway.verify_tokenizer_identity()
            assert verified is False
            assert "manifest-attested" in detail
            summary = gateway.verification_report().summary()
            assert summary["tokenizer_identity_verified_live"] is False
        finally:
            server.shutdown()
            thread.join(timeout=5)
            server.server_close()

    async def test_open_server_reports_no_enforcement(self) -> None:
        import json
        import threading
        from http.server import BaseHTTPRequestHandler, HTTPServer

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                body = json.dumps({"data": [{"id": "served-alias"}]}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args: object) -> None:
                pass

        server = HTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        port = server.server_address[1]
        try:
            # A key IS configured but the server accepts anyone: NOT enforced.
            gateway = _gateway(endpoint=f"http://127.0.0.1:{port}", api_key="op-key")
            enforced = await gateway.verify_server_authentication()
            assert enforced is False
            assert (
                gateway.verification_report().summary()[
                    "server_authentication_enforced"
                ]
                is False
            )
        finally:
            server.shutdown()
            thread.join(timeout=5)
            server.server_close()

    async def test_no_key_configured_reports_no_enforcement(self) -> None:
        gateway = _gateway()
        assert await gateway.verify_server_authentication() is False


# ---------------------------------------------------------------------------
# validated training manifests
# ---------------------------------------------------------------------------


def _manifest(**overrides: object) -> TrainingManifest:
    kwargs: dict[str, object] = {
        "job_name": "adapter-job",
        "base_model_id": "model-1",
        "base_model_version": "v1",
        "base_model_artifact_sha256": _HEX,
        "dataset_id": "dataset-1",
        "dataset_version": "v1",
        "dataset_artifact_sha256": _HEX2,
        "adapter_name": "adapter-1",
        "learning_rate": 0.0001,
        "batch_size": 8,
        "max_steps": 1000,
        "resource_limits": ResourceLimits(
            max_gpu_hours=4.0, max_memory_gb=64.0, max_steps=1000
        ),
        "authorization": ExecutionAuthorization(
            authorized_by="operator@lightworld.local",
            scope="adapter-training:model-1:dataset-1",
        ),
    }
    kwargs.update(overrides)
    return TrainingManifest(**kwargs)  # type: ignore[arg-type]


def _validate(manifest: TrainingManifest, **overrides: object) -> tuple[bool, list[str]]:
    defaults: dict[str, object] = {
        "dataset_permits_training": True,
        "dataset_recorded_sha256": _HEX2,
        "model_recorded_sha256": _HEX,
        "execution_authorized_globally": True,
    }
    defaults.update(overrides)
    return validate_training_manifest(manifest, **defaults)  # type: ignore[arg-type]


class TestTrainingManifestValidation:
    def test_valid_manifest_passes(self) -> None:
        ok, reasons = _validate(_manifest())
        assert ok is True, reasons
        assert reasons == []

    def test_binding_mismatch_is_refused(self) -> None:
        ok, reasons = _validate(_manifest(), model_recorded_sha256="ff" * 32)
        assert ok is False
        assert any("model artifact hash" in reason for reason in reasons)

    def test_dataset_permission_recheck_refuses(self) -> None:
        ok, reasons = _validate(_manifest(), dataset_permits_training=False)
        assert ok is False
        assert any("does not permit TRAINING" in reason for reason in reasons)

    def test_resource_caps_are_enforced(self) -> None:
        manifest = _manifest(
            resource_limits=ResourceLimits(
                max_gpu_hours=10_000.0, max_memory_gb=64.0, max_steps=1000
            )
        )
        ok, reasons = _validate(manifest)
        assert ok is False
        assert any("max_gpu_hours" in reason for reason in reasons)

    def test_execution_authorization_is_required(self) -> None:
        ok, reasons = _validate(_manifest(), execution_authorized_globally=False)
        assert ok is False
        assert any("TRAINING_EXECUTION_AUTHORIZED" in reason for reason in reasons)
        # A per-job authorization block that names nobody is invalid too.
        bad = _manifest(
            authorization=ExecutionAuthorization(authorized_by="", scope="")
        )
        ok2, reasons2 = _validate(bad)
        assert ok2 is False
        assert any("authorization" in reason for reason in reasons2)

    def test_production_promotion_flag_stays_off_by_default(self) -> None:
        settings = Settings(environment="dev")
        assert settings.production_promotion_enabled is False
        assert settings.training_execution_authorized is False
