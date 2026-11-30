"""DIRECTIVE 009 Task 1: SAFE checkpoint serialization tests (stdlib).

The safe container (safetensors tensor blob + canonical JSON header,
bound to the exact job and manifest) replaces every unrestricted-pickle
checkpoint path. These tests cover the pure-JSON paths, binding
verification, and malformed-container refusal without requiring torch;
the tensor round-trip runs in ``test_genuine_training_d008.py``.
"""
from __future__ import annotations

import json

import pytest

from lightworld_ai.research.training.safe_checkpoint import (
    FORMAT,
    MAGIC,
    SafeCheckpointError,
    deserialize_safe_checkpoint,
    serialize_safe_checkpoint,
    verify_checkpoint_binding,
)


def _state(job_id: str = "job-1", manifest_sha256: str = "m" * 64) -> dict:
    return {
        "format": FORMAT,
        "job_id": job_id,
        "manifest_sha256": manifest_sha256,
        "step": 4,
        "epoch": 1,
        "cursor": 2,
        "order": [3, 1, 0, 2],
        "tokens_seen": 128,
        "scheduler_state": {"last_epoch": 3},
    }


class TestSafeContainerRoundTrip:
    def test_json_only_state_round_trips(self) -> None:
        payload = serialize_safe_checkpoint(_state())
        assert payload[: len(MAGIC)] == MAGIC
        state = deserialize_safe_checkpoint(payload)
        assert state["step"] == 4
        assert state["order"] == [3, 1, 0, 2]
        assert state["scheduler_state"] == {"last_epoch": 3}
        assert state["job_id"] == "job-1"
        assert state["manifest_sha256"] == "m" * 64

    def test_serialization_is_deterministic(self) -> None:
        first = serialize_safe_checkpoint(_state())
        second = serialize_safe_checkpoint(_state())
        assert first == second

    def test_missing_binding_fields_refused(self) -> None:
        state = _state()
        del state["job_id"]
        with pytest.raises(SafeCheckpointError, match="job_id"):
            serialize_safe_checkpoint(state)
        state = _state()
        state["manifest_sha256"] = ""
        with pytest.raises(SafeCheckpointError, match="manifest_sha256"):
            serialize_safe_checkpoint(state)

    def test_wrong_format_refused_at_serialization(self) -> None:
        state = _state()
        state["format"] = "something-else"
        with pytest.raises(SafeCheckpointError, match="format"):
            serialize_safe_checkpoint(state)


class TestMalformedContainers:
    def test_pickle_magic_refused(self) -> None:
        # A torch pickle blob starts with protocol markers, never MAGIC.
        with pytest.raises(SafeCheckpointError, match="magic"):
            deserialize_safe_checkpoint(b"\x80\x04\x95pickle-bytes\x00\x00")

    def test_truncated_container_refused(self) -> None:
        payload = serialize_safe_checkpoint(_state())
        with pytest.raises(SafeCheckpointError, match="truncated"):
            deserialize_safe_checkpoint(payload[:5])

    def test_tampered_header_refused(self) -> None:
        payload = bytearray(serialize_safe_checkpoint(_state()))
        # Corrupt the header's opening brace (always invalid JSON).
        header_start = len(MAGIC) + 4
        payload[header_start] = 0x5F
        with pytest.raises(SafeCheckpointError):
            deserialize_safe_checkpoint(bytes(payload))

    def test_missing_format_in_header_refused(self) -> None:
        raw = json.dumps({"step": 1}).encode("utf-8")
        payload = MAGIC + (len(raw)).to_bytes(4, "big") + raw
        with pytest.raises(SafeCheckpointError, match="format"):
            deserialize_safe_checkpoint(payload)


class TestBindingVerification:
    def test_correct_binding_verifies(self) -> None:
        payload = serialize_safe_checkpoint(_state(job_id="job-9"))
        state = verify_checkpoint_binding(
            payload, job_id="job-9", manifest_sha256="m" * 64
        )
        assert state["job_id"] == "job-9"

    def test_cross_job_binding_refused(self) -> None:
        payload = serialize_safe_checkpoint(_state(job_id="job-a"))
        with pytest.raises(SafeCheckpointError, match="cross-job"):
            verify_checkpoint_binding(
                payload, job_id="job-b", manifest_sha256="m" * 64
            )

    def test_cross_manifest_binding_refused(self) -> None:
        payload = serialize_safe_checkpoint(_state())
        with pytest.raises(SafeCheckpointError, match="cross-manifest"):
            verify_checkpoint_binding(
                payload, job_id="job-1", manifest_sha256="z" * 64
            )

    def test_reference_json_payload_binding_verified(self) -> None:
        # The deterministic-reference backend's pure-JSON payload carries
        # the same binding fields and verifies through the same gate.
        reference = json.dumps(
            {
                "backend": "deterministic-reference",
                "job_id": "job-ref",
                "manifest_sha256": "r" * 64,
                "step": 3,
                "tokens": 99,
            }
        ).encode("utf-8")
        state = verify_checkpoint_binding(
            reference, job_id="job-ref", manifest_sha256="r" * 64
        )
        assert state["job_id"] == "job-ref"
        with pytest.raises(SafeCheckpointError, match="cross-job"):
            verify_checkpoint_binding(
                reference, job_id="job-other", manifest_sha256="r" * 64
            )

    def test_foreign_bytes_refused(self) -> None:
        with pytest.raises(SafeCheckpointError, match="neither"):
            verify_checkpoint_binding(
                b"\x00\x01\x02", job_id="job-x", manifest_sha256="q" * 64
            )
