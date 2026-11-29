"""Checkpoint management: manifests, hashes and retention policy (P1-C).

Checkpoint artifacts are content-addressed: every checkpoint manifest carries
the sha256 of its artifact, and verification recomputes it. The retention
policy (keep best + rolling last-N) is pure logic - no filesystem or object
store is touched here.
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class CheckpointManifest:
    step: int
    metrics: dict[str, float]
    artifact_sha256: str
    created_at: str
    notes: str = ""

    def __post_init__(self) -> None:
        if self.step < 0:
            raise ValueError(f"step must be >= 0: {self.step}")
        if len(self.artifact_sha256) != 64:
            raise ValueError("artifact_sha256 must be a 64-char sha256 hex digest")


def checkpoint_sha256(artifact_bytes: bytes) -> str:
    """Deterministic content hash of a checkpoint artifact."""
    return hashlib.sha256(artifact_bytes).hexdigest()


def checkpoint_sha256_file(
    path: Path | str, chunk_size: int = 1024 * 1024
) -> tuple[str, int]:
    """Stream-hash a checkpoint FILE (DIRECTIVE 007 Task 5).

    Returns (sha256, size). Checkpoints can be large; the hash is computed
    in bounded chunks, never by loading the artifact into memory.
    """
    artifact_path = Path(path)
    digest = hashlib.sha256()
    size = 0
    with artifact_path.open("rb") as handle:
        while True:
            chunk = handle.read(chunk_size)
            if not chunk:
                break
            digest.update(chunk)
            size += len(chunk)
    return digest.hexdigest(), size


def verify_checkpoint_path(
    manifest: CheckpointManifest, path: Path | str
) -> tuple[bool, str]:
    """Verify a checkpoint artifact FILE against its manifest (DIRECTIVE 007
    Task 5). A missing or mutated artifact refuses with a concrete reason;
    verification is never inferred from the file name or size alone."""
    artifact_path = Path(path)
    if not artifact_path.is_file():
        return False, f"checkpoint artifact missing: {artifact_path}"
    try:
        digest, size = checkpoint_sha256_file(artifact_path)
    except OSError as exc:
        return False, f"checkpoint artifact unreadable: {exc}"
    if digest != manifest.artifact_sha256:
        return False, (
            "checkpoint artifact hash mismatch: "
            f"expected {manifest.artifact_sha256[:12]}..., "
            f"computed {digest[:12]}... ({size} bytes)"
        )
    return True, f"verified ({size} bytes)"


def verify_checkpoint(manifest: CheckpointManifest, artifact_bytes: bytes) -> bool:
    """Recompute the artifact hash and compare with the manifest."""
    return checkpoint_sha256(artifact_bytes) == manifest.artifact_sha256


@dataclass(frozen=True)
class CheckpointPolicy:
    """Retention policy: keep the best metric checkpoints plus the last N."""

    keep_last: int = 2
    keep_best: int = 1
    best_metric: str = "eval/loss"
    best_direction: str = "min"  # "min" | "max"

    def __post_init__(self) -> None:
        if self.keep_last < 0 or self.keep_best < 0:
            raise ValueError("keep_last/keep_best must be >= 0")
        if self.best_direction not in {"min", "max"}:
            raise ValueError(f"unknown direction: {self.best_direction}")

    def select(
        self, checkpoints: list[CheckpointManifest]
    ) -> list[CheckpointManifest]:
        """Apply the retention policy deterministically.

        Keeps the last ``keep_last`` by step order plus the ``keep_best``
        checkpoints by the configured metric; returns them sorted by step.
        """
        if not checkpoints:
            return []
        ordered = sorted(checkpoints, key=lambda c: c.step)
        keep: set[int] = set()
        if self.keep_last > 0:
            for manifest in ordered[-self.keep_last :]:
                keep.add(manifest.step)
        if self.keep_best:
            with_metric = [c for c in checkpoints if self.best_metric in c.metrics]
            if with_metric:
                reverse = self.best_direction == "max"
                ranked = sorted(
                    with_metric,
                    key=lambda c: c.metrics[self.best_metric],
                    reverse=reverse,
                )
                for manifest in ranked[: self.keep_best]:
                    keep.add(manifest.step)
        selected = [c for c in ordered if c.step in keep]
        return sorted(selected, key=lambda c: c.step)
