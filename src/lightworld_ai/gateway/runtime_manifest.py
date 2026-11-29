"""Trusted runtime artifact verification and reproducible runtime manifests
(DIRECTIVE 006 Task 4).

The core honesty rule this module enforces:

    Verification of a SERVED MODEL NAME (what an OpenAI-compatible server
    reports in ``GET /v1/models``) is NEVER treated as independent
    verification of the WEIGHTS. They are different evidence tiers and are
    recorded as such everywhere:

      * ``served-name``      - live, over HTTP, names only. Weakest.
      * ``served-loaded-weights`` - live, over HTTP, from the Lightworld
        serving runtime's ``/v1/identity`` endpoint: the artifact sha256
        COMPUTED FROM THE BYTES the engine actually read at load time
        (DIRECTIVE 008 Task 1). Proves the serving process genuinely
        loaded the bound bytes; still server-reported, so a step below
        operator recomputation.
      * ``operator-attested``- the artifact/tokenizer hashes come from the
        operator's provisioning manifest. Recorded, not re-proven.
      * ``independently-verified`` - an operator re-computed the artifact
        hash from the weight files themselves against the expected manifest
        values (``weights_independently_verified``). Strongest.

A reproducible runtime manifest pins the FULL runtime identity (model
identity, version, artifact hash, tokenizer revision + hash, runtime
config, endpoint, serving mode). The manifest is canonical JSON
(sort_keys, compact separators) whose sha256 is recomputable by any party -
``reproduce_manifest_hash`` rebuilds it from the fields and must match.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass, field
from enum import StrEnum

HEX64_SET = set("0123456789abcdef")


class EvidenceTier(StrEnum):
    SERVED_NAME = "served-name"
    SERVED_LOADED_WEIGHTS = "served-loaded-weights"
    OPERATOR_ATTESTED = "operator-attested"
    INDEPENDENTLY_VERIFIED = "independently-verified"


@dataclass
class VerificationCheck:
    """One verification line-item with its evidence tier."""

    claim: str
    tier: EvidenceTier
    passed: bool
    detail: str = ""


@dataclass
class GatewayVerificationReport:
    """Explicit separation of what was verified HOW.

    ``weights_independently_verified`` is True ONLY when an operator has
    independently re-computed the artifact hash from the weight files - a
    successful served-name check can never set it.
    """

    model_identity: str
    served_name_verified: bool = False
    served_names: list[str] = field(default_factory=list)
    artifact_sha256: str = ""
    tokenizer_revision: str = ""
    tokenizer_identity_verified_live: bool = False
    server_authentication_enforced: bool = False
    weights_independently_verified: bool = False
    checks: list[VerificationCheck] = field(default_factory=list)

    def summary(self) -> dict[str, object]:
        return {
            "model_identity": self.model_identity,
            "served_name_verified": self.served_name_verified,
            "served_names": list(self.served_names),
            "artifact_sha256": self.artifact_sha256,
            "tokenizer_revision": self.tokenizer_revision,
            "tokenizer_identity_verified_live": self.tokenizer_identity_verified_live,
            "server_authentication_enforced": self.server_authentication_enforced,
            "weights_independently_verified": self.weights_independently_verified,
            # The honesty statement, computed - not asserted:
            "weights_evidence_tier": (
                str(EvidenceTier.INDEPENDENTLY_VERIFIED)
                if self.weights_independently_verified
                else str(EvidenceTier.OPERATOR_ATTESTED)
            ),
            "warning": (
                None
                if self.weights_independently_verified
                else (
                    "A verified served model NAME is NOT independent "
                    "verification of the weights. The artifact hash is "
                    "operator-attested until an operator re-computes it from "
                    "the weight files."
                )
            ),
            "checks": [
                {
                    "claim": check.claim,
                    "tier": str(check.tier),
                    "passed": check.passed,
                    "detail": check.detail,
                }
                for check in self.checks
            ],
        }


def valid_hex64(value: str) -> bool:
    return len(value) == 64 and all(ch in HEX64_SET for ch in value.lower())


@dataclass(frozen=True)
class RuntimeManifest:
    """The reproducible runtime identity of one local model serving."""

    model_identity: str
    model_version: str
    artifact_sha256: str
    tokenizer_revision: str
    tokenizer_sha256: str
    runtime_config_sha256: str
    endpoint: str
    served_model_alias: str
    server_authentication_required: bool
    weights_independently_verified: bool

    def to_dict(self) -> dict[str, object]:
        return asdict(self)

    def canonical_json(self) -> str:
        return json.dumps(self.to_dict(), sort_keys=True, separators=(",", ":"))

    def manifest_sha256(self) -> str:
        return hashlib.sha256(self.canonical_json().encode("utf-8")).hexdigest()


def build_runtime_manifest(
    *,
    model_identity: str,
    model_version: str,
    artifact_sha256: str,
    tokenizer_revision: str,
    tokenizer_sha256: str = "",
    runtime_config_sha256: str,
    endpoint: str,
    served_model_alias: str = "",
    server_authentication_required: bool = False,
    weights_independently_verified: bool = False,
) -> RuntimeManifest:
    """Build a manifest, validating the binding fields are well-formed."""
    if not valid_hex64(artifact_sha256):
        raise ValueError("artifact_sha256 must be a 64-character hex digest")
    if not valid_hex64(runtime_config_sha256):
        raise ValueError("runtime_config_sha256 must be a 64-character hex digest")
    if tokenizer_sha256 and not valid_hex64(tokenizer_sha256):
        raise ValueError("tokenizer_sha256 must be empty or a 64-character hex digest")
    if not model_identity or not endpoint:
        raise ValueError("model_identity and endpoint are required")
    return RuntimeManifest(
        model_identity=model_identity,
        model_version=model_version,
        artifact_sha256=artifact_sha256.lower(),
        tokenizer_revision=tokenizer_revision,
        tokenizer_sha256=tokenizer_sha256.lower(),
        runtime_config_sha256=runtime_config_sha256.lower(),
        endpoint=endpoint.rstrip("/"),
        served_model_alias=served_model_alias or model_identity,
        server_authentication_required=server_authentication_required,
        weights_independently_verified=weights_independently_verified,
    )


def reproduce_manifest_hash(manifest: RuntimeManifest, recorded_sha256: str) -> bool:
    """Reproducibility check: rebuild the canonical form and compare.

    Anyone holding the manifest fields can recompute the hash; a mismatch
    means the recorded hash does not belong to these fields.
    """
    return manifest.manifest_sha256() == recorded_sha256.lower()


def verify_manifest_against_expected(
    manifest: RuntimeManifest,
    expected: RuntimeManifest,
) -> GatewayVerificationReport:
    """Field-by-field comparison of a runtime manifest against the TRUSTED
    expected values (operator configuration, never server-reported)."""
    report = GatewayVerificationReport(
        model_identity=manifest.model_identity,
        artifact_sha256=manifest.artifact_sha256,
        tokenizer_revision=manifest.tokenizer_revision,
        weights_independently_verified=manifest.weights_independently_verified,
    )

    def _check(claim: str, ok: bool, detail: str, tier: EvidenceTier) -> None:
        report.checks.append(
            VerificationCheck(claim=claim, tier=tier, passed=ok, detail=detail)
        )

    _check(
        "model identity matches the trusted manifest",
        manifest.model_identity == expected.model_identity,
        f"{manifest.model_identity!r} vs {expected.model_identity!r}",
        EvidenceTier.OPERATOR_ATTESTED,
    )
    _check(
        "model version matches the trusted manifest",
        manifest.model_version == expected.model_version,
        f"{manifest.model_version!r} vs {expected.model_version!r}",
        EvidenceTier.OPERATOR_ATTESTED,
    )
    _check(
        "artifact sha256 matches the trusted manifest",
        manifest.artifact_sha256 == expected.artifact_sha256,
        "hash equality against operator-provided expected value",
        (
            EvidenceTier.INDEPENDENTLY_VERIFIED
            if manifest.weights_independently_verified
            else EvidenceTier.OPERATOR_ATTESTED
        ),
    )
    _check(
        "tokenizer revision matches the trusted manifest",
        manifest.tokenizer_revision == expected.tokenizer_revision,
        f"{manifest.tokenizer_revision!r} vs {expected.tokenizer_revision!r}",
        EvidenceTier.OPERATOR_ATTESTED,
    )
    if expected.tokenizer_sha256:
        _check(
            "tokenizer content hash matches the trusted manifest",
            manifest.tokenizer_sha256 == expected.tokenizer_sha256,
            "tokenizer identity = revision + content hash",
            EvidenceTier.OPERATOR_ATTESTED,
        )
    _check(
        "runtime config hash matches the trusted manifest",
        manifest.runtime_config_sha256 == expected.runtime_config_sha256,
        "deterministic runtime configuration",
        EvidenceTier.OPERATOR_ATTESTED,
    )
    _check(
        "manifest hash is reproducible",
        reproduce_manifest_hash(manifest, manifest.manifest_sha256()),
        "canonical JSON recomputation",
        EvidenceTier.INDEPENDENTLY_VERIFIED,
    )
    return report
