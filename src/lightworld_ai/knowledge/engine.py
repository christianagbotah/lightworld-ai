"""Ghana National Knowledge Engine (DIRECTIVE 009 Task 2).

The comprehensive source-review, acquisition and ingestion facade over
the knowledge stack, covering Ghanaian education, agriculture,
economics, business, law, healthcare, engineering, taxation, public
services and other approved sectors.

Layers (fail-closed throughout):

* **Sector registry** — the canonical Ghanaian sector classification
  recorded on every reviewed source.
* **Licensing + commercial-use review** — :func:`review_source`: the
  explicit review workflow determining permitted uses AND whether the
  license determination covers COMMERCIAL platform use. Commercial use
  is never inferred from public accessibility: it defaults to NOT
  permitted and requires a recorded reviewer, license reference and
  rationale. Training use additionally requires the commercial-use
  determination (an explicitly licensed-for-training source that
  forbids commercial use cannot feed a commercial product).
* **Incremental indexing** — :func:`compute_index_delta` +
  :func:`apply_incremental_index`: chunk-level deltas between the
  indexed version and the new document. Unchanged chunks KEEP their
  rows and embeddings (their expensive artifacts); only added and
  removed chunks touch the index.
* **Human content review** — :func:`review_content_version` records the
  human decision for an ingested content version; real (non-synthetic)
  content serves retrieval ONLY after an approving review
  (:func:`content_serving_allowed` is the retrieval-side gate).
* **Dataset export for authorized training** —
  :func:`export_training_dataset`: emits a registered, content-hashed
  dataset artifact from a source ONLY when every gate passes (approved
  source, explicit TRAINING permission, commercial-use determination,
  human-approved content version) with the split assignment bound
  through the training-integrity module (DIRECTIVE 009 Task 1).

Publicly accessible information is NEVER automatically licensed for
model training; every export is a reviewed, audited decision.
"""
from __future__ import annotations

import hashlib
import random
from collections import defaultdict, deque
from dataclasses import dataclass, field
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from lightworld_ai.models import (
    AuditEventModel,
    DatasetModel,
    KnowledgeContentReviewModel,
    SourceChunkModel,
    SourceModel,
)

# ----------------------------------------------------------------------
# Sector registry.
# ----------------------------------------------------------------------
GHANA_SECTORS: dict[str, str] = {
    "education": "Education policy, curriculum, assessment, schools",
    "agriculture": "Agriculture, cocoa, fisheries, extension, agribusiness",
    "economics": "Macroeconomic indicators, statistics, monetary policy",
    "business": "Business registration, investment, trade, industry",
    "law": "Acts of Parliament, regulations, courts, legal guidance",
    "healthcare": "Health services, public-health guidance, facilities",
    "engineering": "Infrastructure, construction, utilities, standards",
    "taxation": "Tax administration, tax law, filing guidance",
    "public-services": "Public services, administrative services, identity",
    # DIRECTIVE 009 Task 2 completion: the registry covers EVERY
    # previously requested Ghanaian industry and public service
    # (backlog coverage list): finance, logistics/customs,
    # construction, mining, culture, religion, tourism, employment,
    # real estate and telecoms alongside the originals.
    "finance": "Banking, insurance, pensions, capital markets, payments",
    "logistics": "Ports, customs, freight, warehousing, transit trade",
    "construction": "Building, contracting, housing development, standards",
    "mining": "Minerals, gold, bauxite, manganese, mining regulation",
    "culture": "Arts, heritage, festivals, creative industries",
    "religion": "Faith communities, religious bodies, practices",
    "tourism": "Hospitality, travel, visitor attractions, tourism policy",
    "employment": "Labour market, jobs, wages, workplace regulation",
    "real-estate": "Land, title registration, property, conveyancing",
    "telecoms": "Communications, spectrum, digital infrastructure, ICT",
    "general": "General reference not classified into a sector",
}

DEFAULT_SECTOR = "general"


class KnowledgeEngineError(ValueError):
    """A knowledge-engine gate refused the operation (fail-closed)."""


def valid_sector(sector: str) -> str:
    normalized = str(sector or "").strip().lower() or DEFAULT_SECTOR
    if normalized not in GHANA_SECTORS:
        raise KnowledgeEngineError(
            f"unknown Ghanaian sector {sector!r}; valid sectors: "
            + ", ".join(sorted(GHANA_SECTORS))
        )
    return normalized


# ----------------------------------------------------------------------
# Licensing + commercial-use review.
# ----------------------------------------------------------------------
async def review_source(
    session: AsyncSession,
    *,
    source: SourceModel,
    reviewer: str,
    approved_uses: list[str],
    license_reference: str,
    sector: str = DEFAULT_SECTOR,
    commercial_use_permitted: bool = False,
    commercial_use_rationale: str = "",
    decision: str = "approved",
    audit: bool = True,
) -> SourceModel:
    """The full source review: licensing + permitted uses + commercial use.

    Fail-closed rules:

    * the license reference must be recorded (a source without a
      license determination is never approved);
    * commercial use requires an explicit rationale and defaults to NOT
      permitted - publicly accessible content is not automatically
      licensed for commercial (or training) use;
    * TRAINING permission additionally requires the commercial-use
      determination, because training artifacts feed a commercial
      product;
    * approving anything requires a reviewer identity.
    """
    if not reviewer.strip():
        raise KnowledgeEngineError("source review requires a reviewer identity")
    if not str(license_reference).strip():
        raise KnowledgeEngineError(
            "source review requires an explicit license reference; "
            "public accessibility is not a licensing determination"
        )
    sector_id = valid_sector(sector)
    if commercial_use_permitted and not str(commercial_use_rationale).strip():
        raise KnowledgeEngineError(
            "commercial-use permission requires a recorded rationale "
            "(license determination for commercial reuse)"
        )
    if "training" in [u.lower() for u in approved_uses] and not commercial_use_permitted:
        raise KnowledgeEngineError(
            "TRAINING permission requires an explicit commercial-use "
            "determination with rationale; a source licensed for training "
            "but not for commercial use cannot feed a commercial product"
        )
    if decision not in ("approved", "denied", "pending"):
        raise KnowledgeEngineError(f"unknown review decision: {decision!r}")

    source.sector = sector_id
    source.license_reference = str(license_reference).strip()
    source.commercial_use_permitted = bool(commercial_use_permitted)
    source.commercial_use_rationale = str(commercial_use_rationale).strip()[:512]
    source.license_reviewed_by = reviewer.strip()
    source.reviewer = reviewer.strip()
    source.approved_uses = [u.lower() for u in approved_uses]
    source.status = decision
    session.add(source)
    if audit:
        session.add(
            AuditEventModel(
                actor=reviewer,
                action="knowledge.source.reviewed",
                detail={
                    "source_id": source.source_id,
                    "sector": sector_id,
                    "decision": decision,
                    "approved_uses": source.approved_uses,
                    "license_reference": source.license_reference,
                    "commercial_use_permitted": source.commercial_use_permitted,
                },
            )
        )
    await session.flush()
    return source


# ----------------------------------------------------------------------
# Incremental indexing.
# ----------------------------------------------------------------------
@dataclass(frozen=True)
class IndexDelta:
    """Chunk-level delta between the indexed version and the new document."""

    kept: tuple[int, ...] = ()  # ordinals of the new doc kept from the index
    added: tuple[int, ...] = ()  # ordinals of the new doc to insert
    removed: int = 0  # indexed chunks with no counterpart in the new doc
    preserved_embeddings: int = 0  # rows whose embedding cost was saved

    @property
    def unchanged(self) -> int:
        return len(self.kept)


def compute_index_delta(
    existing: list[str], new_chunks: list[str]
) -> IndexDelta:
    """Compute the chunk-level delta for an incremental re-index.

    Chunks are matched by CONTENT HASH across the two versions; each
    new chunk with existing content is KEPT (its stored row and
    embedding survive), novel chunks are ADDED and indexed chunks with
    no counterpart are REMOVED. Document order is preserved by ordinal
    reassignment in :func:`apply_incremental_index`.
    """
    existing_hashes: dict[str, deque[int]] = defaultdict(deque)
    for ordinal, content in enumerate(existing):
        existing_hashes[_chunk_hash(content)].append(ordinal)
    kept: list[int] = []
    added: list[int] = []
    for ordinal, content in enumerate(new_chunks):
        matches = existing_hashes[_chunk_hash(content)]
        if matches:
            matches.popleft()
            kept.append(ordinal)
        else:
            added.append(ordinal)
    removed = sum(len(matches) for matches in existing_hashes.values())
    return IndexDelta(
        kept=tuple(kept),
        added=tuple(added),
        removed=max(0, removed),
        preserved_embeddings=len(kept),
    )


async def apply_incremental_index(
    session: AsyncSession,
    *,
    source: SourceModel,
    new_chunks: list[str],
    embedder: object,
    now: datetime | None = None,
) -> IndexDelta:
    """Re-index the source incrementally: keep unchanged chunk rows.

    Unchanged chunks keep their stored ROWS (identity, created_at and,
    critically, their computed EMBEDDING - the expensive index
    artifact); only added chunks are embedded and inserted, only
    vanished chunks are deleted. Ordinals are reassigned to the new
    document order. Returns the applied delta for honest reporting.
    """
    from lightworld_ai.knowledge.retrieval import EmbeddingProvider

    assert isinstance(embedder, EmbeddingProvider)
    now = now or datetime.now(UTC)
    rows = (
        (
            await session.execute(
                select(SourceChunkModel).where(
                    SourceChunkModel.source_id == source.source_id
                )
            )
        )
        .scalars()
        .all()
    )
    rows = sorted(rows, key=lambda row: (row.ordinal, row.id))
    delta = compute_index_delta([row.content for row in rows], new_chunks)
    by_hash: dict[str, deque[SourceChunkModel]] = defaultdict(deque)
    for row in rows:
        by_hash[_chunk_hash(row.content)].append(row)

    for ordinal, content in enumerate(new_chunks):
        matches = by_hash[_chunk_hash(content)]
        if matches:
            row = matches.popleft()
            row.ordinal = ordinal
        else:
            session.add(
                SourceChunkModel(
                    source_id=source.source_id,
                    ordinal=ordinal,
                    content=content,
                    embedding=embedder.embed(content),
                    created_at=now,
                )
            )
    for matches in by_hash.values():
        for row in matches:
            await session.delete(row)
    await session.flush()
    return delta


def _chunk_hash(content: str) -> str:
    return hashlib.sha256(str(content).encode("utf-8")).hexdigest()


# ----------------------------------------------------------------------
# Human content review (fail-closed serving).
# ----------------------------------------------------------------------
_REVIEW_DECISIONS = ("approved", "rejected")


async def review_content_version(
    session: AsyncSession,
    *,
    source: SourceModel,
    content_version: str,
    reviewer: str,
    decision: str,
    notes: str = "",
    audit: bool = True,
) -> KnowledgeContentReviewModel:
    """Record a HUMAN review decision for one ingested content version.

    DIRECTIVE 009 correction: the approval binds to the source's
    CURRENT content version AND the IMMUTABLE content hash of the
    currently ingested snapshot (``source.ingested_sha256``). Reviews
    for a version that is not the source's current version are
    refused (fail-closed): operators review what is actually indexed,
    never hypothetical future content. Because the hash is immutable,
    a recorded approval can never silently carry over to content that
    changed after the review.
    """
    if decision not in _REVIEW_DECISIONS:
        raise KnowledgeEngineError(
            f"content review decision must be one of {_REVIEW_DECISIONS}"
        )
    if not reviewer.strip():
        raise KnowledgeEngineError("content review requires a reviewer identity")
    if str(content_version) != str(source.content_version):
        raise KnowledgeEngineError(
            "content review refused: reviews bind to the source's "
            f"CURRENT content version ({source.content_version!r}); "
            f"cannot review version {content_version!r}"
        )
    record = KnowledgeContentReviewModel(
        source_id=source.source_id,
        content_version=str(content_version),
        content_sha256=str(source.ingested_sha256 or ""),
        decision=decision,
        reviewer=reviewer.strip(),
        notes=str(notes).strip()[:1024],
    )
    session.add(record)
    if audit:
        session.add(
            AuditEventModel(
                actor=reviewer,
                action="knowledge.content.reviewed",
                detail={
                    "source_id": source.source_id,
                    "content_version": str(content_version),
                    "content_sha256": str(source.ingested_sha256 or ""),
                    "decision": decision,
                },
            )
        )
    await session.flush()
    return record


async def content_serving_allowed(
    session: AsyncSession, source: SourceModel
) -> bool:
    """The retrieval-side serving gate.

    Synthetic fixture sources are exempt (explicitly labelled
    development data). Real sources serve ONLY their CURRENT content
    version when that version carries at least one APPROVED human
    review AND the review's immutable content hash matches the hash
    of the content that is ACTUALLY ingested right now. A review
    recorded against different content (a stale approval, a legacy
    unbound row, or a version string that was re-used after content
    changed) never authorizes serving - fail-closed.
    """
    if source.synthetic:
        return True
    reviews = (
        (
            await session.execute(
                select(KnowledgeContentReviewModel)
                .where(
                    KnowledgeContentReviewModel.source_id == source.source_id,
                    KnowledgeContentReviewModel.content_version
                    == source.content_version,
                )
                .order_by(KnowledgeContentReviewModel.id.desc())
            )
        )
        .scalars()
        .all()
    )
    if not reviews:
        return False
    latest = reviews[0]
    if latest.decision != "approved":
        return False
    # Hash binding: the approval covers the reviewed snapshot ONLY.
    current_hash = str(source.ingested_sha256 or "")
    return str(latest.content_sha256 or "") == current_hash


# ----------------------------------------------------------------------
# Dataset export for authorized training.
# ----------------------------------------------------------------------
@dataclass
class TrainingDatasetExport:
    """The emitted training-dataset artifact record."""

    dataset_id: str
    artifact_sha256: str
    splits_sha256: str
    item_count: int
    splits: dict[str, list[int]] = field(default_factory=dict)


async def export_training_dataset(
    session: AsyncSession,
    *,
    source: SourceModel,
    dataset_id: str,
    actor: str,
    seed: int = 20261130,
    split_fractions: tuple[float, float, float] = (0.8, 0.1, 0.1),
    audit: bool = True,
) -> TrainingDatasetExport:
    """Export reviewed, training-permitted source content as a dataset.

    GATES (all fail-closed, all audited):

    * the source must be APPROVED with explicit TRAINING permission;
    * the licensing + COMMERCIAL-USE review must exist and permit
      commercial use (publicly accessible information is never
      automatically licensed for model training - and training
      artifacts feed a commercial product);
    * the CURRENT content version must carry an APPROVED human review;
    * the source must have indexed content to export.

    The export registers a content-hashed dataset (per-item sha256 +
    artifact hash, provenance-bound to the source) with a deterministic
    seeded train/validation/test split whose assignment hash is bound
    through the training-integrity module, ready for a validated
    training manifest.
    """
    from lightworld_ai.research.datasets import register_dataset
    from lightworld_ai.research.training.integrity import splits_binding_sha256

    if source.status != "approved":
        raise KnowledgeEngineError(
            f"training-dataset export refused: source {source.source_id} "
            f"is not approved (status={source.status})"
        )
    if "training" not in (source.approved_uses or []):
        raise KnowledgeEngineError(
            f"training-dataset export refused: source {source.source_id} "
            "does not carry explicit TRAINING permission (public "
            "accessibility is not a license to train)"
        )
    if not source.commercial_use_permitted:
        raise KnowledgeEngineError(
            f"training-dataset export refused: source {source.source_id} "
            "has no commercial-use determination permitting it"
        )
    if not (source.license_reviewed_by or "").strip():
        raise KnowledgeEngineError(
            f"training-dataset export refused: source {source.source_id} "
            "carries no licensing review record"
        )
    if not await content_serving_allowed(session, source):
        raise KnowledgeEngineError(
            f"training-dataset export refused: content version "
            f"{source.content_version} of {source.source_id} has no "
            "approving human review"
        )
    chunk_rows = (
        (
            await session.execute(
                select(SourceChunkModel)
                .where(SourceChunkModel.source_id == source.source_id)
                .order_by(SourceChunkModel.ordinal)
            )
        )
        .scalars()
        .all()
    )
    items = [row.content for row in chunk_rows]
    if not items:
        raise KnowledgeEngineError(
            f"training-dataset export refused: source {source.source_id} "
            "has no indexed content"
        )

    # Deterministic seeded split (train/validation/test) over ordinals.
    # random.Random(seed) is a REPRODUCIBILITY primitive (deterministic
    # dataset versioning), never a security-sensitive value.
    train_fraction, validation_fraction, _test = split_fractions
    order = list(range(len(items)))
    random.Random(seed).shuffle(order)  # noqa: S311 - determinism, not crypto
    train_end = int(len(items) * train_fraction)
    validation_end = train_end + int(len(items) * validation_fraction)
    splits = {
        "train": sorted(order[:train_end]),
        "validation": sorted(order[train_end:validation_end]),
        "test": sorted(order[validation_end:]),
    }
    if min(len(v) for v in splits.values()) == 0:
        raise KnowledgeEngineError(
            "training-dataset export refused: too few items for a "
            "train/validation/test split"
        )
    splits_sha = splits_binding_sha256(splits)

    dataset = await register_dataset(
        session,
        dataset_id=dataset_id,
        name=f"Ghana knowledge export: {source.title}",
        version="v1",
        description=(
            f"Authorized training export from reviewed source "
            f"{source.source_id} (content version "
            f"{source.content_version}); deterministic seeded split."
        ),
        license_reference=source.license_reference,
        permitted_uses=["training"],
        items=items,
        provenance={
            "origin": "ghana-knowledge-engine",
            "source_id": source.source_id,
            "source_content_version": source.content_version,
            "sector": source.sector,
            "commercial_use_permitted": True,
            "commercial_use_rationale": source.commercial_use_rationale,
            "content_review": "human-approved content version required",
            "dataset_splits_sha256": splits_sha,
            "seed": seed,
        },
        actor=actor,
        synthetic=False,
    )
    if audit:
        session.add(
            AuditEventModel(
                actor=actor,
                action="knowledge.training_dataset_exported",
                detail={
                    "dataset_id": dataset.dataset_id,
                    "source_id": source.source_id,
                    "sector": source.sector,
                    "item_count": len(items),
                    "artifact_sha256": dataset.artifact_sha256,
                    "dataset_splits_sha256": splits_sha,
                    "license_reference": source.license_reference,
                },
            )
        )
    await session.flush()
    return TrainingDatasetExport(
        dataset_id=dataset.dataset_id,
        artifact_sha256=str(dataset.artifact_sha256),
        splits_sha256=splits_sha,
        item_count=len(items),
        splits=splits,
    )


async def source_training_dataset(
    session: AsyncSession, dataset_id: str
) -> DatasetModel | None:
    """Resolve an exported training dataset record (or None)."""
    return await session.get(DatasetModel, dataset_id)


__all__ = [
    "DEFAULT_SECTOR",
    "GHANA_SECTORS",
    "IndexDelta",
    "KnowledgeEngineError",
    "TrainingDatasetExport",
    "apply_incremental_index",
    "compute_index_delta",
    "content_serving_allowed",
    "export_training_dataset",
    "review_content_version",
    "review_source",
    "source_training_dataset",
    "valid_sector",
]
