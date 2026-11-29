"""DIRECTIVE 007 Task 5: actual model execution integrity regressions.

Covers:
  * independent on-disk hashing of weight and tokenizer artifacts
    (deterministic combined digests; mutation detection);
  * the enforcement gate: with ``require_independent_verification``, the
    local gateway REFUSES traffic when verification is missing, stale or
    mismatched - a settings flag alone can never satisfy it;
  * training-authorization hardening: non-finite resource limits refused,
    inconsistent step caps refused, EXACT scope binding, operator binding;
  * checkpoint artifact file verification (missing/mutated refused).
"""
from __future__ import annotations

import hashlib
import time
from pathlib import Path
from typing import ClassVar

import pytest

from lightworld_ai.gateway.local import LocalGatewayError, LocalOpenWeightGateway
from lightworld_ai.gateway.weight_verification import (
    ArtifactVerificationError,
    hash_tokenizer_files,
    hash_weight_files,
    is_verification_fresh,
    verify_tokenizer_artifacts,
    verify_weight_artifact,
)
from lightworld_ai.research.training.checkpoints import (
    CheckpointManifest,
    verify_checkpoint_path,
)
from lightworld_ai.research.training_manifest import (
    ExecutionAuthorization,
    ResourceLimits,
    TrainingManifest,
    canonical_training_scope,
    validate_training_manifest,
)


def _make_weights_dir(tmp_path: Path) -> tuple[Path, str]:
    weights = tmp_path / "weights"
    weights.mkdir()
    (weights / "model-000.safetensors").write_bytes(b"fake-weights-part-one")
    (weights / "model-001.safetensors").write_bytes(b"fake-weights-part-two")
    evidence = hash_weight_files(weights)
    return weights, str(evidence["combined_sha256"])


def _make_manifest(
    *,
    max_steps: int = 100,
    limit_steps: int | None = None,
    scope: str | None = None,
    authorized_by: str = "ops@lightworld.local",
) -> TrainingManifest:
    digest = "a" * 64
    manifest = TrainingManifest(
        job_name="twi-adapter-v1",
        base_model_id="lumi-base-7b",
        base_model_version="v1",
        base_model_artifact_sha256=digest,
        dataset_id="twi-corpus",
        dataset_version="v2",
        dataset_artifact_sha256=digest.replace("a", "b"),
        adapter_name="twi-lora",
        learning_rate=1e-4,
        batch_size=8,
        max_steps=max_steps,
        resource_limits=ResourceLimits(
            max_gpu_hours=12.0,
            max_memory_gb=64.0,
            max_steps=limit_steps if limit_steps is not None else max_steps,
        ),
        authorization=ExecutionAuthorization(
            authorized_by=authorized_by,
            scope=scope
            if scope is not None
            else canonical_training_scope("lumi-base-7b", "twi-corpus"),
        ),
    )
    return manifest


class TestIndependentArtifactVerification:
    def test_combined_hash_is_deterministic(self, tmp_path: Path) -> None:
        weights, combined = _make_weights_dir(tmp_path)
        again = hash_weight_files(weights)
        assert again["combined_sha256"] == combined
        assert again["file_count"] == 2

    def test_hash_independent_of_creation_order(self, tmp_path: Path) -> None:
        first = tmp_path / "a"
        second = tmp_path / "b"
        first.mkdir()
        second.mkdir()
        (first / "w.safetensors").write_bytes(b"same")
        (second / "w.safetensors").write_bytes(b"same")
        left = hash_weight_files(first)
        right = hash_weight_files(second)
        # Same single file content -> same file hash; combined covers the
        # relative path, so identical layouts hash identically.
        assert left["combined_sha256"] == right["combined_sha256"]

    def test_mutation_changes_the_hash(self, tmp_path: Path) -> None:
        weights, combined = _make_weights_dir(tmp_path)
        (weights / "model-001.safetensors").write_bytes(b"CORRUPTED")
        evidence = hash_weight_files(weights)
        assert evidence["combined_sha256"] != combined

    def test_verify_against_expected_passes_and_fails(
        self, tmp_path: Path
    ) -> None:
        weights, combined = _make_weights_dir(tmp_path)
        report = verify_weight_artifact(weights, combined)
        assert report.verified
        (weights / "model-001.safetensors").write_bytes(b"tampered")
        failed = verify_weight_artifact(weights, combined)
        assert not failed.verified
        assert "refused" in failed.reason

    def test_missing_directory_raises(self, tmp_path: Path) -> None:
        with pytest.raises(ArtifactVerificationError):
            hash_weight_files(tmp_path / "does-not-exist")

    def test_tokenizer_verification(self, tmp_path: Path) -> None:
        tok = tmp_path / "tokenizer"
        tok.mkdir()
        (tok / "tokenizer.json").write_bytes(b'{"vocab": {}}')
        (tok / "merges.txt").write_bytes(b"##a b\n")
        evidence = hash_tokenizer_files(tok)
        combined = str(evidence["combined_sha256"])
        report = verify_tokenizer_artifacts(tok, combined)
        assert report.verified
        mismatch = verify_tokenizer_artifacts(tok, "f" * 64)
        assert not mismatch.verified

    def test_staleness_gate(self) -> None:
        assert is_verification_fresh(time.time(), 3600)
        assert not is_verification_fresh(time.time() - 7200, 3600)
        # A non-positive max age disables freshness entirely.
        assert not is_verification_fresh(time.time(), 0)


class TestGatewayEnforcement:
    def _gateway(self, **overrides: object) -> LocalOpenWeightGateway:
        params: dict[str, object] = dict(
            endpoint="http://127.0.0.1:9",
            model_identity="lumi-base-7b",
            model_version="v1",
            artifact_sha256="c" * 64,
            tokenizer_revision="twi-tokenizer-v3",
            runtime_config_sha256="d" * 64,
        )
        params.update(overrides)
        return LocalOpenWeightGateway(**params)  # type: ignore[arg-type]

    @pytest.mark.anyio
    async def test_refuses_when_verification_required_and_missing(self) -> None:
        gateway = self._gateway(require_independent_verification=True)
        with pytest.raises(LocalGatewayError) as excinfo:
            await gateway.verify_served_model()
        assert "REQUIRED" in str(excinfo.value)

    @pytest.mark.anyio
    async def test_flag_alone_cannot_satisfy_enforcement(self) -> None:
        """The DIRECTIVE 006 operator flag upgrades a LABEL, never the
        enforcement gate: without on-disk verification traffic refuses."""
        gateway = self._gateway(
            require_independent_verification=True,
            weights_independently_verified=True,
        )
        with pytest.raises(LocalGatewayError):
            await gateway.verify_served_model()

    def test_matching_verification_arms_and_upgrades(self, tmp_path: Path) -> None:
        weights, combined = _make_weights_dir(tmp_path)
        gateway = self._gateway(artifact_sha256=combined)
        report = verify_weight_artifact(weights, combined)
        gateway.record_independent_verification(report)
        state = gateway.independent_verification_state()
        assert state["verified"] is True
        assert state["fresh"] is True
        summary = gateway.verification_report().summary()
        assert summary["weights_independently_verified"] is True
        assert summary["weights_evidence_tier"] == "independently-verified"

    def test_successful_report_for_unrelated_weights_is_rejected(self, tmp_path: Path) -> None:
        weights, combined = _make_weights_dir(tmp_path)
        gateway = self._gateway(artifact_sha256="c" * 64)
        report = verify_weight_artifact(weights, combined)
        assert report.verified
        gateway.record_independent_verification(report)
        state = gateway.independent_verification_state()
        assert state["verified"] is False
        assert state["mismatched"] is True

    @pytest.mark.anyio
    async def test_mismatched_verification_poisons_the_gateway(
        self, tmp_path: Path
    ) -> None:
        weights, _combined = _make_weights_dir(tmp_path)
        gateway = self._gateway(
            artifact_sha256="c" * 64, require_independent_verification=True
        )
        failed = verify_weight_artifact(weights, "c" * 64)
        gateway.record_independent_verification(failed)
        with pytest.raises(LocalGatewayError) as excinfo:
            await gateway.verify_served_model()
        assert "mismatch" in str(excinfo.value)

    @pytest.mark.anyio
    async def test_stale_verification_refuses(self, tmp_path: Path) -> None:
        weights, combined = _make_weights_dir(tmp_path)
        gateway = self._gateway(
            artifact_sha256=combined,
            require_independent_verification=True,
            verification_max_age_seconds=60,
        )
        report = verify_weight_artifact(weights, combined)
        gateway.record_independent_verification(report)
        # Age the recorded verification beyond the freshness window.
        assert gateway._independent_verification is not None
        gateway._independent_verification["verified_at"] = (
            time.time() - 3600
        )
        with pytest.raises(LocalGatewayError) as excinfo:
            await gateway.verify_served_model()
        assert "stale" in str(excinfo.value)


class TestTrainingAuthorizationHardening:
    _valid_kwargs: ClassVar[dict[str, object]] = dict(
        dataset_permits_training=True,
        dataset_recorded_sha256="b" * 64,
        model_recorded_sha256="a" * 64,
        execution_authorized_globally=True,
    )

    def test_valid_manifest_passes(self) -> None:
        manifest = _make_manifest()
        ok, reasons = validate_training_manifest(manifest, **self._valid_kwargs)
        assert ok, reasons

    def test_nonfinite_gpu_hours_refused(self) -> None:
        manifest = _make_manifest()
        broken = TrainingManifest(
            **{
                **manifest.to_dict(),
                "resource_limits": ResourceLimits(
                    max_gpu_hours=float("nan"),
                    max_memory_gb=64.0,
                    max_steps=manifest.max_steps,
                ),
                "authorization": manifest.authorization,
            }
        )
        ok, reasons = validate_training_manifest(broken, **self._valid_kwargs)
        assert not ok
        assert any("finite" in reason for reason in reasons)

    def test_infinite_memory_refused(self) -> None:
        manifest = _make_manifest()
        broken = TrainingManifest(
            **{
                **manifest.to_dict(),
                "resource_limits": ResourceLimits(
                    max_gpu_hours=12.0,
                    max_memory_gb=float("inf"),
                    max_steps=manifest.max_steps,
                ),
                "authorization": manifest.authorization,
            }
        )
        ok, reasons = validate_training_manifest(broken, **self._valid_kwargs)
        assert not ok
        assert any("finite" in reason for reason in reasons)

    def test_inconsistent_step_caps_refused(self) -> None:
        manifest = _make_manifest(max_steps=100, limit_steps=250)
        ok, reasons = validate_training_manifest(manifest, **self._valid_kwargs)
        assert not ok
        assert any("inconsistent training step caps" in r for r in reasons)

    def test_scope_must_match_bindings_exactly(self) -> None:
        manifest = _make_manifest(scope="adapter-training:some-other-model:x")
        ok, reasons = validate_training_manifest(manifest, **self._valid_kwargs)
        assert not ok
        assert any("scope does not match" in r for r in reasons)

    def test_operator_binding_enforced(self) -> None:
        manifest = _make_manifest(authorized_by="other-ops@lightworld.local")
        ok, reasons = validate_training_manifest(
            manifest, **self._valid_kwargs, authenticated_operator="ops@lightworld.local"
        )
        assert not ok
        assert any("different operator" in r for r in reasons)

    def test_matching_operator_passes(self) -> None:
        manifest = _make_manifest(authorized_by="ops@lightworld.local")
        ok, reasons = validate_training_manifest(
            manifest, **self._valid_kwargs, authenticated_operator="ops@lightworld.local"
        )
        assert ok, reasons

    def test_nan_learning_rate_refused(self) -> None:
        manifest = _make_manifest()
        broken = TrainingManifest(
            **{
                **manifest.to_dict(),
                "learning_rate": float("nan"),
                "resource_limits": manifest.resource_limits,
                "authorization": manifest.authorization,
            }
        )
        ok, reasons = validate_training_manifest(broken, **self._valid_kwargs)
        assert not ok
        assert any("learning_rate" in r for r in reasons)


class TestCheckpointFileVerification:
    def test_verify_written_checkpoint(self, tmp_path: Path) -> None:
        artifact = tmp_path / "step-100.ckpt"
        payload = b"checkpoint-payload-" + hashlib.sha256(b"seed").digest()
        artifact.write_bytes(payload)
        manifest = CheckpointManifest(
            step=100,
            metrics={"eval/loss": 0.42},
            artifact_sha256=hashlib.sha256(payload).hexdigest(),
            created_at="2026-11-30T00:00:00+00:00",
        )
        ok, reason = verify_checkpoint_path(manifest, artifact)
        assert ok, reason

    def test_missing_checkpoint_refused(self, tmp_path: Path) -> None:
        manifest = CheckpointManifest(
            step=100,
            metrics={},
            artifact_sha256="e" * 64,
            created_at="2026-11-30T00:00:00+00:00",
        )
        ok, reason = verify_checkpoint_path(manifest, tmp_path / "gone.ckpt")
        assert not ok
        assert "missing" in reason

    def test_mutated_checkpoint_refused(self, tmp_path: Path) -> None:
        artifact = tmp_path / "step-101.ckpt"
        artifact.write_bytes(b"original")
        manifest = CheckpointManifest(
            step=101,
            metrics={},
            artifact_sha256=hashlib.sha256(b"original").hexdigest(),
            created_at="2026-11-30T00:00:00+00:00",
        )
        artifact.write_bytes(b"MUTATED!!!")
        ok, reason = verify_checkpoint_path(manifest, artifact)
        assert not ok
        assert "mismatch" in reason


def test_future_verification_timestamp_is_not_fresh() -> None:
    assert not is_verification_fresh(time.time() + 3600, 7200)


def test_weight_hash_rejects_symlink(tmp_path: Path) -> None:
    weights, _ = _make_weights_dir(tmp_path)
    (weights / "linked.safetensors").symlink_to(weights / "model-000.safetensors")
    with pytest.raises(ArtifactVerificationError, match="symlink"):
        hash_weight_files(weights)
