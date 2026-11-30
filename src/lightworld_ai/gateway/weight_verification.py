"""Independent runtime artifact verification (DIRECTIVE 007 Task 5).

Beyond configurable verification FLAGS: this module re-computes evidence
from the actual artifacts on disk. A settings flag can only ever carry an
operator's CLAIM; the functions here produce INDEPENDENT evidence:

  * :func:`hash_weight_files` - streams every weight file in a directory
    (sorted by relative path for determinism) and computes a combined
    sha256 over the (path, size, file-digest) records. Re-runs are
    reproducible; any mutated/truncated/extra file changes the result.
  * :func:`verify_weight_artifact` - compares the on-disk recomputation
    against the EXPECTED manifest value and reports a pass/fail with
    details. Mismatches refuse, never downgrade to a warning.
  * :func:`verify_tokenizer_artifacts` - the same independent check for
    tokenizer files (vocab/merges/config), binding tokenizer identity to
    content, not to a revision string.
  * :func:`is_verification_fresh` - staleness gate: verification evidence
    older than the configured max age is REJECTED (stale verification is
    treated as no verification).

Honesty contract (unchanged from DIRECTIVE 006): a verified served model
NAME is still never treated as weight verification. What this module adds
is the ability to UPGRADE the evidence tier only from on-disk hash
equality - and to REFUSE service when independent verification is
required but missing, mismatched or stale.
"""
from __future__ import annotations

import hashlib
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import cast

CHUNK_SIZE = 1024 * 1024
WEIGHT_SUFFIXES = {".safetensors", ".bin", ".gguf", ".pt", ".pth", ".ckpt"}
TOKENIZER_SUFFIXES = {".model", ".json", ".vocab", ".merges", ".txt"}


class ArtifactVerificationError(Exception):
    """The artifact verification could not be performed (fail-closed)."""


def hash_single_file(path: Path) -> tuple[str, int]:
    """Stream a file and return (sha256, size). Raises on unreadable files."""
    digest = hashlib.sha256()
    size = 0
    with path.open("rb") as handle:
        while True:
            chunk = handle.read(CHUNK_SIZE)
            if not chunk:
                break
            digest.update(chunk)
            size += len(chunk)
    return digest.hexdigest(), size


def _hash_artifact_set(root: Path, allowed_suffixes: set[str]) -> dict[str, object]:
    """Deterministic combined hash over the artifact files under root.

    DIRECTIVE 010: the provisioning tool's operator metadata
    (``manifest.json``) is EXCLUDED everywhere - it is provenance ABOUT
    the artifact, not part of the model identity. (It is not a weight
    suffix anyway; the exclusion keeps the tokenizer set stable across
    provisioning and later re-verification.)
    """
    resolved = root.resolve()
    if not resolved.is_dir():
        raise ArtifactVerificationError(f"artifact directory not found: {root}")
    records: list[tuple[str, int, str]] = []
    for path in sorted(resolved.rglob("*")):
        if path.is_symlink():
            raise ArtifactVerificationError("artifact symlinks are not permitted")
        if not path.is_file():
            continue
        if path.name.lower() == "manifest.json":
            continue
        if path.suffix.lower() not in allowed_suffixes:
            continue
        digest, size = hash_single_file(path)
        records.append((str(path.relative_to(resolved)), size, digest))
    if not records:
        raise ArtifactVerificationError(
            f"no artifact files with suffixes {sorted(allowed_suffixes)} "
            f"found under {root}"
        )
    combined = hashlib.sha256()
    for relative_path, size, digest in records:
        combined.update(
            f"{relative_path}\x00{size}\x00{digest}\n".encode()
        )
    total_bytes = sum(size for _path, size, _digest in records)
    return {
        "combined_sha256": combined.hexdigest(),
        "files": [
            {"path": p, "size_bytes": s, "sha256": d} for p, s, d in records
        ],
        "file_count": len(records),
        "total_bytes": total_bytes,
        "root": str(resolved),
    }


def hash_weight_files(weights_dir: Path) -> dict[str, object]:
    """Independently hash the weight files under ``weights_dir``."""
    return _hash_artifact_set(weights_dir, WEIGHT_SUFFIXES)


def hash_tokenizer_files(tokenizer_dir: Path) -> dict[str, object]:
    """Independently hash the tokenizer artifacts under ``tokenizer_dir``."""
    return _hash_artifact_set(tokenizer_dir, TOKENIZER_SUFFIXES)


@dataclass
class ArtifactVerificationReport:
    verified: bool
    expected_sha256: str
    computed_sha256: str
    file_count: int
    total_bytes: int
    files: list[dict[str, object]] = field(default_factory=list)
    reason: str = ""

    def to_dict(self) -> dict[str, object]:
        return {
            "verified": self.verified,
            "expected_sha256": self.expected_sha256,
            "computed_sha256": self.computed_sha256,
            "file_count": self.file_count,
            "total_bytes": self.total_bytes,
            "files": list(self.files),
            "reason": self.reason,
        }


def verify_weight_artifact(
    weights_dir: Path, expected_sha256: str
) -> ArtifactVerificationReport:
    """Re-compute the weight artifact hash on disk and compare.

    Raises :class:`ArtifactVerificationError` when the directory is missing
    or empty (verification cannot be performed); a HASH MISMATCH is a
    report with ``verified=False`` (the refusal decision belongs to the
    caller, and it must refuse).
    """
    evidence = hash_weight_files(weights_dir)
    computed = str(evidence["combined_sha256"])
    expected = expected_sha256.lower()
    verified = bool(expected) and computed == expected
    return ArtifactVerificationReport(
        verified=verified,
        expected_sha256=expected,
        computed_sha256=computed,
        file_count=int(str(evidence["file_count"])),
        total_bytes=int(str(evidence["total_bytes"])),
        files=cast("list[dict[str, object]]", evidence["files"]),
        reason=""
        if verified
        else (
            "computed weight-artifact hash does not match the expected "
            "manifest value; the served weights must be refused"
        ),
    )


def verify_tokenizer_artifacts(
    tokenizer_dir: Path, expected_sha256: str
) -> ArtifactVerificationReport:
    """Re-compute the tokenizer artifact hash on disk and compare."""
    evidence = hash_tokenizer_files(tokenizer_dir)
    computed = str(evidence["combined_sha256"])
    expected = expected_sha256.lower()
    verified = bool(expected) and computed == expected
    return ArtifactVerificationReport(
        verified=verified,
        expected_sha256=expected,
        computed_sha256=computed,
        file_count=int(str(evidence["file_count"])),
        total_bytes=int(str(evidence["total_bytes"])),
        files=cast("list[dict[str, object]]", evidence["files"]),
        reason=""
        if verified
        else (
            "computed tokenizer-artifact hash does not match the expected "
            "manifest value; the tokenizer identity is not proven"
        ),
    )


def is_verification_fresh(verified_at: float, max_age_seconds: float) -> bool:
    """Staleness gate: verification older than max age counts as absent."""
    if max_age_seconds <= 0:
        return False
    return 0 <= (time.time() - verified_at) <= max_age_seconds
