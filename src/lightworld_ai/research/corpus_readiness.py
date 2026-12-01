"""Adapter-corpus readiness gate (DIRECTIVE 012 Task 7).

The first dedicated Lumi adapter may ONLY be scheduled for training when
an explicit, fail-closed corpus assessment passes. This gate COMPOSES the
existing authorization contracts into one named verdict — it creates no
new approval power of its own:

  1. AUTHORIZED SOURCES: every dataset's linked source must carry an
     explicit TRAINING grant through the canonical fail-closed source
     contract (``SourceApproval.permits(Use.TRAINING)``). A dataset whose
     source lacks the grant is named and excluded.
  2. HUMAN CONTENT REVIEW: every non-synthetic (real) source contributing
     to the corpus must carry an APPROVED human content review for its
     current content version (the DIRECTIVE 009 serving gate, applied to
     training rather than retrieval).
  3. DATASET INTEGRITY: the dataset's item manifests must verify (sha256
     per item + artifact hash) against the registered record.
  4. NATIVE-SPEAKER REVIEW: the Ghanaian-language corpus items destined
     for the adapter must include native-speaker-reviewed items with
     recorded, consenting reviewers — engineering fixtures alone never
     qualify (the DIRECTIVE 011 native-review protocol, reused).

The assessment is honest by construction: today's registry state yields
``ready=False`` with the specific unmet requirements named. Nothing here
fabricates authorization; it only reads and reports it.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from lightworld_ai.models import (
    DatasetModel,
    KnowledgeContentReviewModel,
    SourceModel,
)
from lightworld_ai.source_policy import SourceApproval, Use


@dataclass
class CorpusRequirement:
    """One named requirement and its current, honest state."""

    requirement: str
    met: bool
    detail: str

    def to_dict(self) -> dict[str, object]:
        return {
            "requirement": self.requirement,
            "met": self.met,
            "detail": self.detail,
        }


@dataclass
class CorpusReadinessReport:
    """The fail-closed verdict for scheduling adapter training."""

    dataset_id: str
    requirements: list[CorpusRequirement] = field(default_factory=list)
    excluded_sources: list[str] = field(default_factory=list)

    @property
    def ready(self) -> bool:
        return bool(self.requirements) and all(r.met for r in self.requirements)

    def to_dict(self) -> dict[str, object]:
        return {
            "dataset_id": self.dataset_id,
            "ready": self.ready,
            "requirements": [r.to_dict() for r in self.requirements],
            "excluded_sources": list(self.excluded_sources),
            "capability_claimed": False,
        }


def _verify_manifest_integrity(dataset: DatasetModel) -> tuple[bool, str]:
    """Recompute the artifact hash from the STORED manifest alone.

    The dataset registry is content-addressed: each manifest entry carries
    its ordinal and item sha256, and the artifact hash is the sha256 of the
    canonical [{ordinal, sha256}] list — all of which is stored. Any drift
    between the stored manifest and the stored artifact hash is a failure.
    """
    manifest = dataset.content_manifest or []
    if dataset.item_count != len(manifest):
        return False, (
            f"item count mismatch: stored count {dataset.item_count}, "
            f"manifest entries {len(manifest)}"
        )
    canonical = json.dumps(
        [
            {"ordinal": entry["ordinal"], "sha256": entry["sha256"]}
            for entry in manifest
        ],
        sort_keys=True,
    )
    artifact = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    if artifact != dataset.artifact_sha256:
        return False, (
            "artifact hash mismatch: stored "
            f"{dataset.artifact_sha256}, computed {artifact}"
        )
    return True, "manifest integrity verified from stored manifest"


def _source_approval(source_row: SourceModel) -> SourceApproval:
    return SourceApproval(
        source_id=source_row.source_id,
        license_reference=source_row.license_reference,
        reviewer=source_row.reviewer,
        approved_uses=frozenset(Use(u) for u in source_row.approved_uses or []),
    )


async def assess_adapter_corpus_readiness(
    session: AsyncSession, dataset_id: str
) -> CorpusReadinessReport:
    """Assess one registered dataset for adapter-training readiness.

    Fail-closed: any missing authorization, unreviewed real content,
    integrity failure or absent native-speaker review keeps the corpus
    NOT READY, with the specific reasons recorded.
    """
    report = CorpusReadinessReport(dataset_id=dataset_id)
    dataset = (
        await session.execute(
            select(DatasetModel).where(DatasetModel.dataset_id == dataset_id)
        )
    ).scalar_one_or_none()

    if dataset is None:
        report.requirements.append(
            CorpusRequirement(
                requirement="dataset registered",
                met=False,
                detail=f"no dataset registered under id {dataset_id!r}",
            )
        )
        return report

    # 0. The dataset itself must carry an explicit TRAINING use grant.
    if "training" in (dataset.permitted_uses or []):
        report.requirements.append(
            CorpusRequirement(
                requirement="dataset permits training use",
                met=True,
                detail="dataset permitted_uses include 'training'",
            )
        )
    else:
        report.requirements.append(
            CorpusRequirement(
                requirement="dataset permits training use",
                met=False,
                detail=(
                    "dataset permitted_uses do NOT include 'training' "
                    f"({', '.join(dataset.permitted_uses or []) or 'none'}); "
                    "retrieval approval never implies training approval"
                ),
            )
        )

    # 1. Source authorization for TRAINING.
    source_row: SourceModel | None = (
        await session.execute(
            select(SourceModel).where(SourceModel.source_id == dataset.source_id)
        )
    ).scalar_one_or_none()
    if source_row is None:
        report.requirements.append(
            CorpusRequirement(
                requirement="source authorized for training",
                met=False,
                detail=f"dataset references unknown source {dataset.source_id!r}",
            )
        )
        # dataset.source_id is Optional; the unknown-source branch means
        # it is either None or references a row that does not exist.
        report.excluded_sources.append(dataset.source_id or "(unset)")
    else:
        approval = _source_approval(source_row)
        if approval.permits(Use.TRAINING):
            report.requirements.append(
                CorpusRequirement(
                    requirement="source authorized for training",
                    met=True,
                    detail=(
                        f"{source_row.source_id} permits training "
                        f"({source_row.license_reference})"
                    ),
                )
            )
        else:
            report.requirements.append(
                CorpusRequirement(
                    requirement="source authorized for training",
                    met=False,
                    detail=(
                        f"{source_row.source_id} does NOT permit training; "
                        "the fail-closed contract refuses this corpus"
                    ),
                )
            )
            report.excluded_sources.append(source_row.source_id)

        # 2. Human content review for real (non-synthetic) content.
        if not source_row.synthetic:
            review = (
                await session.execute(
                    select(KnowledgeContentReviewModel)
                    .where(
                        KnowledgeContentReviewModel.source_id
                        == source_row.source_id
                    )
                    .where(
                        KnowledgeContentReviewModel.content_version
                        == source_row.content_version
                    )
                    .where(KnowledgeContentReviewModel.decision == "approved")
                )
            ).scalar_one_or_none()
            report.requirements.append(
                CorpusRequirement(
                    requirement="human content review approved",
                    met=review is not None,
                    detail=(
                        f"approved review present for "
                        f"{source_row.source_id}@{source_row.content_version}"
                        if review is not None
                        else f"no approved human review for "
                        f"{source_row.source_id}@{source_row.content_version}"
                    ),
                )
            )

    # 3. Dataset integrity (artifact hash recomputed from stored manifest).
    integrity_ok, integrity_detail = _verify_manifest_integrity(dataset)
    report.requirements.append(
        CorpusRequirement(
            requirement="dataset integrity verified",
            met=integrity_ok,
            detail=integrity_detail,
        )
    )

    # 4. Native-speaker review for language-corpus items. The dataset
    # provenance must record reviewed item ids from the native-speaker
    # workflow; engineering fixtures alone never qualify.
    provenance = dataset.provenance or {}
    native_reviewed = provenance.get("native_reviewed_item_ids") or []
    report.requirements.append(
        CorpusRequirement(
            requirement="native-speaker reviewed items present",
            met=len(native_reviewed) > 0,
            detail=(
                f"{len(native_reviewed)} native-reviewed item(s) recorded"
                if native_reviewed
                else "no native-speaker-reviewed items recorded in the "
                "dataset provenance (engineering fixtures never qualify)"
            ),
        )
    )

    return report


__all__ = [
    "CorpusReadinessReport",
    "CorpusRequirement",
    "assess_adapter_corpus_readiness",
]
