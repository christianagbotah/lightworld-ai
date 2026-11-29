"""P1-002: dataset registry, versioning, provenance and integrity checks.

Rights-cleared dataset artifacts. Fail-closed rules:
  * a dataset whose requested uses include TRAINING requires a linked source
    that permits TRAINING through the canonical SourceApproval contract -
    synthetic fixtures only permit retrieval, so no training dataset can be
    created from them;
  * integrity is content-addressed: every item is hashed (sha256) and the
    manifest as a whole carries an artifact hash.
"""
from __future__ import annotations

import hashlib
import json

from sqlalchemy.ext.asyncio import AsyncSession

from lightworld_ai.models import AuditEventModel, DatasetModel, SourceModel
from lightworld_ai.source_policy import SourceApproval, Use

_ALLOWED_USES = {u.value for u in Use}


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def build_manifest(items: list[str]) -> tuple[list[dict[str, object]], str]:
    """Content-addressed manifest: per-item hashes + artifact hash."""
    manifest: list[dict[str, object]] = [
        {"ordinal": index, "sha256": sha256_text(item), "length": len(item)}
        for index, item in enumerate(items)
    ]
    canonical = json.dumps(
        [{"ordinal": m["ordinal"], "sha256": m["sha256"]} for m in manifest],
        sort_keys=True,
    )
    artifact_sha256 = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    return manifest, artifact_sha256


async def register_dataset(
    session: AsyncSession,
    *,
    dataset_id: str,
    name: str,
    version: str,
    description: str,
    license_reference: str,
    permitted_uses: list[str],
    items: list[str],
    provenance: dict[str, object],
    actor: str,
    synthetic: bool = True,
) -> DatasetModel:
    """Register a versioned dataset artifact manifest (P1-002).

    ``synthetic`` (default True) marks development fixtures; datasets built
    from verified, reviewed sources must declare synthetic=False explicitly
    - only those can ever support production promotion (P1-A fail-closed).
    """
    invalid = [u for u in permitted_uses if u not in _ALLOWED_USES]
    if invalid:
        raise ValueError(f"unknown uses: {invalid}")
    existing = await session.get(DatasetModel, dataset_id)
    if existing is not None and existing.version == version:
        raise ValueError(f"dataset already registered at this version: {dataset_id}@{version}")
    if not items:
        raise ValueError("dataset must contain at least one item")

    manifest, artifact_sha256 = build_manifest(items)

    # Fail-closed training permission: find the linked source, rebuild the
    # canonical SourceApproval and require TRAINING permission explicitly.
    source_id = provenance.get("source_id")
    source_row: SourceModel | None = None
    if source_id:
        source_row = await session.get(SourceModel, str(source_id))
    if "training" in permitted_uses:
        if source_row is None:
            raise ValueError(
                "training use requires a linked approved source permitting TRAINING"
            )
        approval = SourceApproval(
            source_id=source_row.source_id,
            license_reference=source_row.license_reference,
            reviewer=source_row.reviewer,
            approved_uses=frozenset(Use(u) for u in source_row.approved_uses or []),
        )
        if not approval.permits(Use.TRAINING):
            raise ValueError(
                f"linked source does not permit TRAINING (fail-closed): {source_row.source_id}"
            )

    model = DatasetModel(
        dataset_id=dataset_id,
        name=name,
        version=version,
        description=description,
        license_reference=license_reference,
        permitted_uses=permitted_uses,
        status="registered",
        synthetic=synthetic,
        source_id=str(source_id) if source_id else None,
        provenance=provenance,
        content_manifest=manifest,
        artifact_sha256=artifact_sha256,
        item_count=len(items),
    )
    session.add(model)
    session.add(
        AuditEventModel(
            actor=actor,
            action="dataset.registered",
            detail={
                "dataset_id": dataset_id,
                "version": version,
                "permitted_uses": permitted_uses,
                "artifact_sha256": artifact_sha256,
                "item_count": len(items),
            },
        )
    )
    await session.flush()
    return model


def verify_integrity(dataset: DatasetModel, items: list[str]) -> tuple[bool, str]:
    """Recompute the content-addressed manifest and compare artifact hash."""
    if len(items) != dataset.item_count:
        return False, f"item count mismatch: expected {dataset.item_count}, got {len(items)}"
    _, artifact = build_manifest(items)
    if artifact != dataset.artifact_sha256:
        return False, (
            f"artifact hash mismatch: stored {dataset.artifact_sha256}, computed {artifact}"
        )
    return True, "integrity verified"


def as_public(dataset: DatasetModel) -> dict[str, object]:
    return {
        "dataset_id": dataset.dataset_id,
        "name": dataset.name,
        "version": dataset.version,
        "description": dataset.description,
        "license_reference": dataset.license_reference,
        "permitted_uses": list(dataset.permitted_uses or []),
        "status": dataset.status,
        "synthetic": dataset.synthetic,
        "source_id": dataset.source_id,
        "provenance": dataset.provenance,
        "artifact_sha256": dataset.artifact_sha256,
        "item_count": dataset.item_count,
        "created_at": dataset.created_at.isoformat(),
    }
