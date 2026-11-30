"""DIRECTIVE 009 Task 1: SAFE checkpoint serialization + binding.

Training checkpoints serialize and restore WITHOUT unrestricted pickle
deserialization. The previous TorchPeft path used ``torch.save`` +
``torch.load(weights_only=False)`` - an arbitrary-code-execution surface
on a hostile artifact. This module replaces it with an explicit,
content-typed container:

* torch Tensors live in a ``safetensors`` blob (no pickle anywhere);
* everything else is plain JSON with reserved marker leaves;
* the container layout is ``MAGIC | u32 header length | header JSON |
  safetensors blob`` and binds the checkpoint to the EXACT job id and
  manifest sha256 it was produced for (restoration refuses mismatches).

The deterministic-reference backend keeps its pure-JSON payload; the
same binding verification covers it (its JSON already carries job_id +
manifest_sha256).

Reserved JSON markers (never produced by ordinary state):

* ``{"$tensor": "<key>"}``  - a tensor leaf stored in the safetensors blob;
* ``{"$ndarray": [..]}``    - a numpy array leaf stored as a JSON list
  (restored via numpy when present; refuses without it).
"""
from __future__ import annotations

import hashlib
import json
import struct
from typing import Any

MAGIC = b"LWCK1\x00"
FORMAT = "lightworld-safe-checkpoint-v1"
_HEADER_STRUCT = struct.Struct(">I")
_TENSOR_MARKER = "$tensor"
_NDARRAY_MARKER = "$ndarray"
_TUPLE_MARKER = "$tuple"
_KEY_INT_PREFIX = "$int:"


class SafeCheckpointError(ValueError):
    """The safe checkpoint container is malformed or mis-bound."""


def _is_tensor(value: object) -> bool:
    return (
        value is not None
        and hasattr(value, "detach")
        and hasattr(value, "shape")
        and hasattr(value, "dtype")
    )


def _is_ndarray(value: object) -> bool:
    return (
        value is not None
        and hasattr(value, "tolist")
        and hasattr(value, "shape")
        and not _is_tensor(value)
    )


def _replace_tensors(value: object, tensors: dict[str, Any]) -> object:
    """Recursively swap tensor/ndarray leaves for JSON markers.

    Non-string dict keys (torch optimizer state uses INTEGER parameter
    ids) are losslessly tagged with ``$int:``; tuples (optimizer
    hyperparameters like ``betas``) round-trip through ``$tuple``
    markers; plain string keys that would collide with the reserved
    prefixes refuse serialization.
    """
    if _is_tensor(value):
        key = f"t{len(tensors)}"
        tensors[key] = value
        return {_TENSOR_MARKER: key}
    if _is_ndarray(value):
        return {_NDARRAY_MARKER: value.tolist()}  # type: ignore[attr-defined]
    if isinstance(value, dict):
        encoded: dict[str, object] = {}
        for k, v in value.items():
            if isinstance(k, int) and not isinstance(k, bool):
                encoded_key = f"{_KEY_INT_PREFIX}{k}"
            elif isinstance(k, str):
                if k.startswith(_KEY_INT_PREFIX):
                    raise SafeCheckpointError(
                        f"string key collides with the reserved prefix: {k!r}"
                    )
                encoded_key = k
            else:
                raise SafeCheckpointError(
                    "checkpoint state carries an unsupported dict key "
                    f"type: {type(k).__name__}; normalize it explicitly"
                )
            encoded[encoded_key] = _replace_tensors(v, tensors)
        return encoded
    if isinstance(value, (list, tuple)):
        items = [_replace_tensors(v, tensors) for v in value]
        if isinstance(value, tuple):
            return {_TUPLE_MARKER: items}
        return items
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    raise SafeCheckpointError(
        f"checkpoint state carries an unsupported leaf type: "
        f"{type(value).__name__}; the safe format refuses it (fail-closed)"
    )


def _restore_markers(value: object, tensors: dict[str, Any]) -> object:
    """Recursively swap JSON markers back for tensors / numpy arrays."""
    if isinstance(value, dict):
        if len(value) == 1:
            marker, name = next(iter(value.items()))
            if marker == _TENSOR_MARKER:
                key = str(name)
                if key not in tensors:
                    raise SafeCheckpointError(
                        f"tensor marker references unknown blob key {key!r}"
                    )
                return tensors[key]
            if marker == _TUPLE_MARKER:
                return tuple(
                    _restore_markers(v, tensors) for v in name  # type: ignore[arg-type]
                )
            if marker == _NDARRAY_MARKER:
                try:
                    import numpy

                    return numpy.asarray(name, dtype=numpy.int64)
                except ImportError as exc:  # pragma: no cover - env-specific
                    raise SafeCheckpointError(
                        "checkpoint carries a numpy array but numpy is not "
                        "installed; restoration refuses (fail-closed)"
                    ) from exc
        restored: dict[object, object] = {}
        for k, v in value.items():
            decoded_key: object
            if isinstance(k, str) and k.startswith(_KEY_INT_PREFIX):
                decoded_key = int(k[len(_KEY_INT_PREFIX) :])
            else:
                decoded_key = k
            restored[decoded_key] = _restore_markers(v, tensors)
        return restored
    if isinstance(value, list):
        return [_restore_markers(v, tensors) for v in value]
    return value


def serialize_safe_checkpoint(state: dict[str, object]) -> bytes:
    """Serialize a training state WITHOUT pickle (safetensors + JSON).

    Every torch tensor leaf moves into a safetensors blob; the remainder
    is canonical JSON. The state MUST carry ``format`` == FORMAT and the
    ``job_id`` / ``manifest_sha256`` binding fields (enforced here so no
    unbound checkpoint can ever be written).
    """
    if not isinstance(state, dict):
        raise SafeCheckpointError("checkpoint state must be a dict")
    if str(state.get("format", "")) != FORMAT:
        raise SafeCheckpointError(
            f"checkpoint state must declare format {FORMAT!r}"
        )
    for required in ("job_id", "manifest_sha256"):
        if not str(state.get(required, "") or ""):
            raise SafeCheckpointError(
                f"checkpoint state must bind {required!r} (checkpoints are "
                "bound to exact jobs and manifests)"
            )
    tensors: dict[str, Any] = {}
    header_state = _replace_tensors(state, tensors)
    if tensors:
        try:
            from safetensors.torch import save as save_safetensors

            blob: bytes = save_safetensors(tensors)
        except ImportError as exc:  # pragma: no cover - env-specific
            raise SafeCheckpointError(
                "tensor-carrying checkpoints require safetensors; it is not "
                "installed and pickle fallback is refused (fail-closed)"
            ) from exc
    else:
        blob = b""
    # Canonical header bytes (deterministic for the same state + tensor
    # assignment order), with the tensor count appended.
    assert isinstance(header_state, dict)
    header_bytes = json.dumps(
        {**header_state, "tensor_count": len(tensors)},
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return (
        MAGIC
        + _HEADER_STRUCT.pack(len(header_bytes))
        + header_bytes
        + blob
    )


def deserialize_safe_checkpoint(payload: bytes) -> dict[str, object]:
    """Restore a training state WITHOUT unrestricted deserialization.

    Parses the container, loads tensors via safetensors (no pickle),
    restores marker leaves and validates the format field. Returns the
    state dict with tensors reconstituted. Raises
    :class:`SafeCheckpointError` on any structural defect.
    """
    if not isinstance(payload, (bytes, bytearray)):
        raise SafeCheckpointError("checkpoint payload must be bytes")
    raw = bytes(payload)
    if len(raw) < len(MAGIC) + _HEADER_STRUCT.size:
        raise SafeCheckpointError("checkpoint payload is truncated")
    if raw[: len(MAGIC)] != MAGIC:
        raise SafeCheckpointError(
            "checkpoint payload does not carry the safe-format magic; "
            "pickle payloads are refused (fail-closed)"
        )
    (header_len,) = _HEADER_STRUCT.unpack_from(raw, len(MAGIC))
    if header_len <= 0:
        raise SafeCheckpointError("checkpoint header length invalid")
    header_start = len(MAGIC) + _HEADER_STRUCT.size
    header_end = header_start + header_len
    if header_end > len(raw):
        raise SafeCheckpointError("checkpoint header overruns the payload")
    try:
        header_state = json.loads(raw[header_start:header_end].decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise SafeCheckpointError(
            f"checkpoint header is not valid JSON: {exc}"
        ) from exc
    if not isinstance(header_state, dict):
        raise SafeCheckpointError("checkpoint header must be an object")
    if str(header_state.get("format", "")) != FORMAT:
        raise SafeCheckpointError(
            f"checkpoint header must declare format {FORMAT!r}"
        )
    blob = raw[header_end:]
    tensor_count = int(str(header_state.get("tensor_count", 0)))
    tensors: dict[str, Any] = {}
    if tensor_count:
        try:
            from safetensors.torch import load as load_safetensors

            tensors = dict(load_safetensors(blob))
        except ImportError as exc:  # pragma: no cover - env-specific
            raise SafeCheckpointError(
                "tensor-carrying checkpoints require safetensors; it is "
                "not installed and pickle fallback is refused (fail-closed)"
            ) from exc
        except Exception as exc:
            raise SafeCheckpointError(
                f"safetensors blob failed to load: {exc}"
            ) from exc
        if len(tensors) != tensor_count:
            raise SafeCheckpointError(
                f"tensor count mismatch: header says {tensor_count}, blob "
                f"holds {len(tensors)}"
            )
    elif blob:
        raise SafeCheckpointError(
            "checkpoint carries a blob but no tensor count; malformed"
        )
    restored = _restore_markers(header_state, tensors)
    if not isinstance(restored, dict):
        raise SafeCheckpointError("restored checkpoint state must be a dict")
    return restored


def verify_checkpoint_binding(
    payload: bytes, *, job_id: str, manifest_sha256: str
) -> dict[str, object]:
    """Verify a checkpoint artifact binds to the EXACT job and manifest.

    Works for both the safe container (magic) and the deterministic
    backend's legacy pure-JSON payload (which already carries the same
    binding fields). Raises :class:`SafeCheckpointError` on ANY mismatch
    - a checkpoint written for another job or another manifest can
    never be restored into this one.
    """
    if payload[: len(MAGIC)] == MAGIC:
        state = deserialize_safe_checkpoint(payload)
    else:
        try:
            state = json.loads(payload.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise SafeCheckpointError(
                "checkpoint payload is neither the safe container nor the "
                f"reference JSON format: {exc}"
            ) from exc
        if not isinstance(state, dict):
            raise SafeCheckpointError("checkpoint payload must be an object")
    payload_job = str(state.get("job_id", "") or "")
    payload_manifest = str(state.get("manifest_sha256", "") or "")
    if payload_job != job_id:
        raise SafeCheckpointError(
            f"checkpoint is bound to job {payload_job[:18]!r}, not "
            f"{job_id[:18]!r}; cross-job restoration refused (fail-closed)"
        )
    if payload_manifest != manifest_sha256:
        raise SafeCheckpointError(
            "checkpoint is bound to manifest "
            f"{payload_manifest[:12]}..., not {manifest_sha256[:12]}...; "
            "cross-manifest restoration refused (fail-closed)"
        )
    return state


def checkpoint_payload_sha256(payload: bytes) -> str:
    """Content hash helper (mirrors checkpoints.checkpoint_sha256)."""
    return hashlib.sha256(payload).hexdigest()


__all__ = [
    "FORMAT",
    "MAGIC",
    "SafeCheckpointError",
    "checkpoint_payload_sha256",
    "deserialize_safe_checkpoint",
    "serialize_safe_checkpoint",
    "verify_checkpoint_binding",
]
