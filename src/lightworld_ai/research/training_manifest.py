"""Validated training manifests and execution authorization (DIRECTIVE 006
Task 4, hardened in DIRECTIVE 007 Task 5).

No training job may be submitted unless ALL of the following hold:

  1. ``TrainingManifest`` validates as a complete, bounded plan (dataset
     binding, model binding, adapter name, bounded hyperparameters,
     resource limits within platform caps).
  2. The dataset actually permits TRAINING (canonical source contract -
     enforced upstream at dataset registration AND re-checked here).
  3. Both model and dataset bindings carry well-formed artifact hashes.
  4. EXPLICIT EXECUTION AUTHORIZATION is present: an operator flag
     (``LIGHTWORLD_TRAINING_EXECUTION_AUTHORIZED``) AND a per-job
     authorization block naming the authorizing operator and the scope.
  5. A local training runtime is actually configured.

DIRECTIVE 007 Task 5 hardening:

  * resource limits reject NON-FINITE values (NaN/inf) - a limit that is
    not a real number bounds nothing;
  * the manifest's ``max_steps`` and the resource-limit ``max_steps`` must
    AGREE (inconsistent step caps are refused);
  * the authorization scope must EQUAL the canonical scope built from the
    manifest's own model and dataset ids (exact authorized scope, not a
    free-text label);
  * the authorizing operator must BE the authenticated operator when one
    is supplied (authorization cannot be laundered through another name).

Every refusal is auditable; the manifest itself is reproducible
(canonical JSON + sha256). Production promotion restrictions elsewhere in
the platform are untouched (``production_promotion_enabled`` stays false
by default and synthetic-only results can never promote).
"""
from __future__ import annotations

import hashlib
import json
import math
from dataclasses import asdict, dataclass, field

MAX_STEPS_CAP = 1_000_000
MAX_GPU_HOURS_CAP = 720
MAX_MEMORY_GB_CAP = 2048
LEARNING_RATE_BOUNDS = (1e-8, 1.0)


class TrainingManifestError(Exception):
    """The training manifest is invalid or unauthorized (fail-closed)."""


def canonical_training_scope(base_model_id: str, dataset_id: str) -> str:
    """The EXACT scope a training authorization must carry.

    Scope binding is structural, not free-text: an authorization is only
    valid for THIS model and THIS dataset.
    """
    return f"adapter-training:{base_model_id}:{dataset_id}"


@dataclass(frozen=True)
class ResourceLimits:
    max_gpu_hours: float
    max_memory_gb: float
    max_steps: int

    def within_platform_caps(self) -> tuple[bool, str]:
        # DIRECTIVE 007 Task 5: non-finite limits bound nothing and are
        # refused outright (bool is rejected too - True is not a limit).
        for name, value in (
            ("max_gpu_hours", self.max_gpu_hours),
            ("max_memory_gb", self.max_memory_gb),
        ):
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                return False, f"{name} must be a real number"
            if not math.isfinite(float(value)):
                return False, f"{name} must be finite (NaN/inf refused)"
        if isinstance(self.max_steps, bool) or not isinstance(self.max_steps, int):
            return False, "max_steps must be an integer"
        if self.max_gpu_hours <= 0 or self.max_gpu_hours > MAX_GPU_HOURS_CAP:
            return False, f"max_gpu_hours must be within (0, {MAX_GPU_HOURS_CAP}]"
        if self.max_memory_gb <= 0 or self.max_memory_gb > MAX_MEMORY_GB_CAP:
            return False, f"max_memory_gb must be within (0, {MAX_MEMORY_GB_CAP}]"
        if self.max_steps <= 0 or self.max_steps > MAX_STEPS_CAP:
            return False, f"max_steps must be within (0, {MAX_STEPS_CAP}]"
        return True, ""


@dataclass(frozen=True)
class ExecutionAuthorization:
    """Per-job explicit execution authorization (operator-issued)."""

    authorized_by: str
    scope: str  # e.g. "adapter-training:<model_id>:<dataset_id>"
    note: str = ""

    def validated(self) -> tuple[bool, str]:
        if not self.authorized_by or "@" not in self.authorized_by:
            return False, "authorization must name the authorizing operator identity"
        if not self.scope:
            return False, "authorization scope is required"
        return True, ""


@dataclass
class TrainingManifest:
    job_name: str
    base_model_id: str
    base_model_version: str
    base_model_artifact_sha256: str
    dataset_id: str
    dataset_version: str
    dataset_artifact_sha256: str
    adapter_name: str
    learning_rate: float
    batch_size: int
    max_steps: int
    resource_limits: ResourceLimits
    authorization: ExecutionAuthorization
    notes: str = ""
    extra_config: dict = field(default_factory=dict)

    def to_dict(self) -> dict[str, object]:
        return asdict(self)

    def canonical_json(self) -> str:
        return json.dumps(self.to_dict(), sort_keys=True, separators=(",", ":"))

    def manifest_sha256(self) -> str:
        return hashlib.sha256(self.canonical_json().encode("utf-8")).hexdigest()


def validate_training_manifest(
    manifest: TrainingManifest,
    *,
    dataset_permits_training: bool,
    dataset_recorded_sha256: str,
    model_recorded_sha256: str,
    execution_authorized_globally: bool,
    authenticated_operator: str | None = None,
) -> tuple[bool, list[str]]:
    """Full fail-closed validation of a training submission.

    Returns (ok, reasons). Reasons are human-readable and auditable.
    When ``authenticated_operator`` is supplied, the manifest's authorizing
    operator must BE that identity (DIRECTIVE 007 Task 5 operator binding).
    """
    reasons: list[str] = []

    if not manifest.job_name:
        reasons.append("job_name is required")
    if not manifest.adapter_name or len(manifest.adapter_name) > 64:
        reasons.append("adapter_name must be 1-64 characters")

    # Artifact hash bindings: training binds to exact immutable artifacts.
    for label, value in (
        ("base_model_artifact_sha256", manifest.base_model_artifact_sha256),
        ("dataset_artifact_sha256", manifest.dataset_artifact_sha256),
    ):
        value_clean = value.lower()
        if len(value_clean) != 64 or not all(ch in "0123456789abcdef" for ch in value_clean):
            reasons.append(f"{label} must be a 64-character hex digest")
    if (
        manifest.dataset_artifact_sha256.lower()
        != (dataset_recorded_sha256 or "").lower()
    ):
        reasons.append(
            "dataset artifact hash in the manifest does not match the "
            "registered dataset record (binding mismatch)"
        )
    if manifest.base_model_artifact_sha256.lower() != (model_recorded_sha256 or "").lower():
        reasons.append(
            "model artifact hash in the manifest does not match the "
            "registered model record (binding mismatch)"
        )

    # Dataset permissions: TRAINING must be explicitly permitted.
    if not dataset_permits_training:
        reasons.append(
            f"dataset {manifest.dataset_id} does not permit TRAINING use "
            "(canonical source contract); training refused"
        )

    # Hyperparameter sanity.
    low, high = LEARNING_RATE_BOUNDS
    if not (low <= manifest.learning_rate <= high):
        reasons.append(f"learning_rate must be within [{low}, {high}]")
    if manifest.batch_size <= 0 or manifest.batch_size > 4096:
        reasons.append("batch_size must be within (0, 4096]")

    # Resource limits within platform caps (non-finite refused inside).
    ok, limit_reason = manifest.resource_limits.within_platform_caps()
    if not ok:
        reasons.append(f"resource limits rejected: {limit_reason}")

    # DIRECTIVE 007 Task 5: inconsistent step caps are refused - the plan
    # and its resource envelope must state the SAME bound.
    if manifest.max_steps != manifest.resource_limits.max_steps:
        reasons.append(
            "inconsistent training step caps: manifest.max_steps "
            f"({manifest.max_steps}) != resource_limits.max_steps "
            f"({manifest.resource_limits.max_steps})"
        )

    # Explicit execution authorization: per-job AND global operator flag.
    auth_ok, auth_reason = manifest.authorization.validated()
    if not auth_ok:
        reasons.append(f"execution authorization invalid: {auth_reason}")
    if not execution_authorized_globally:
        reasons.append(
            "LIGHTWORLD_TRAINING_EXECUTION_AUTHORIZED is not set; training "
            "execution is disabled platform-wide until an operator authorizes it"
        )

    # DIRECTIVE 007 Task 5: EXACT authorized scope - the authorization must
    # name THIS model and THIS dataset, structurally.
    expected_scope = canonical_training_scope(
        manifest.base_model_id, manifest.dataset_id
    )
    if manifest.authorization.scope != expected_scope:
        reasons.append(
            "authorization scope does not match the manifest bindings: "
            f"expected {expected_scope!r}, got "
            f"{manifest.authorization.scope!r}"
        )

    # DIRECTIVE 007 Task 5: operator binding - the authorizing operator
    # must be the authenticated operator when one is supplied.
    if authenticated_operator is not None and (
        manifest.authorization.authorized_by != authenticated_operator
    ):
        reasons.append(
            "execution authorization was issued by a different operator: "
            f"authorized_by={manifest.authorization.authorized_by!r} but "
            f"authenticated operator is {authenticated_operator!r}"
        )

    return (len(reasons) == 0, reasons)
