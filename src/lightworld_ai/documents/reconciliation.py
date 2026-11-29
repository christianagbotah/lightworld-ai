"""Orphaned document blob reconciliation (DIRECTIVE 007 Task 2).

The content-addressed store can drift from the database in two directions:

  * ORPHAN BLOBS - a file exists under ``<root>/tenants/<tenant>/xx/<digest>``
    but no document record references it. This happens when a delete commits
    its metadata but blob cleanup fails (the fail-safe design in
    ``documents.service.delete_document`` deliberately prefers leaving an
    orphan over destroying a referenced blob).
  * MISSING BLOBS - a record references a digest that is not on disk
    (manual tampering, restored partial backup). Reconciliation REPORTS
    these; it never silently "fixes" records.

Reconciliation is strictly additive-safety: it deletes a blob ONLY when no
record of ANY status in that tenant references its digest. Records are never
deleted by reconciliation. The whole pass runs under the per-tenant advisory
lock (``lock_tenant``) so a concurrent upload/delete cannot race the scan.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from lightworld_ai.billing.service import lock_tenant
from lightworld_ai.documents import storage as storage_module
from lightworld_ai.models import AuditEventModel, DocumentModel

logger = logging.getLogger(__name__)

HEX_DIGITS = set("0123456789abcdef")


@dataclass
class ReconciliationReport:
    """Auditable outcome of one reconciliation pass."""

    tenants_scanned: int = 0
    scanned_blobs: int = 0
    referenced_blobs: int = 0
    orphans_deleted: int = 0
    orphan_bytes_reclaimed: int = 0
    orphans_failed: list[str] = field(default_factory=list)
    missing_blobs: list[str] = field(default_factory=list)
    skipped_paths: list[str] = field(default_factory=list)
    last_tenant_locked: str = ""

    def to_dict(self) -> dict[str, object]:
        return {
            "tenants_scanned": self.tenants_scanned,
            "scanned_blobs": self.scanned_blobs,
            "referenced_blobs": self.referenced_blobs,
            "orphans_deleted": self.orphans_deleted,
            "orphan_bytes_reclaimed": self.orphan_bytes_reclaimed,
            "orphans_failed": list(self.orphans_failed),
            "missing_blobs": list(self.missing_blobs),
            "skipped_paths": list(self.skipped_paths),
        }


def _is_shard_dir(name: str) -> bool:
    """Content-addressed shard prefixes are exactly two hex characters."""
    return len(name) == 2 and all(ch in HEX_DIGITS for ch in name)


def _is_digest_name(name: str) -> bool:
    return len(name) == 64 and all(ch in HEX_DIGITS for ch in name)


async def lock_tenant_or_skip(
    session: AsyncSession, tenant_id: str, report: ReconciliationReport
) -> None:
    """Take the tenant lock; a directory with no tenant ROW is reported and
    left untouched (fail-safe: reconciliation never guesses)."""
    try:
        await lock_tenant(session, tenant_id)
    except LookupError:
        report.skipped_paths.append(f"<tenant-directory-without-record>:{tenant_id}")
        return
    report.last_tenant_locked = tenant_id


async def reconcile_document_storage(
    session: AsyncSession,
    *,
    storage_root: Path,
    actor_email: str,
) -> ReconciliationReport:
    """Scan every tenant directory and delete only unreferenced blobs.

    For each tenant found on disk:
      1. take the tenant's advisory lock (serializes against uploads and
         deletes, mirroring the delete path's discipline);
      2. build the referenced-digest set from the DOCUMENT RECORDS (any
         status - quarantined rows have no blob but a harmless extra set
         entry, and a digest that becomes referenced mid-pass stays safe);
      3. delete files whose digest is referenced by nothing;
      4. report referenced digests whose blob file is missing;
      5. audit the pass for the tenant when anything was deleted.
    """
    report = ReconciliationReport()
    tenants_dir = storage_root / "tenants"
    if not tenants_dir.is_dir():
        return report
    for tenant_dir in sorted(p for p in tenants_dir.iterdir() if p.is_dir()):
        tenant_id = tenant_dir.name
        try:
            storage_module._safe_segment(tenant_id)
        except storage_module.DocumentStorageError:
            report.skipped_paths.append(str(tenant_dir))
            continue
        resolved_base = tenant_dir.resolve()
        if resolved_base != (storage_root / "tenants" / tenant_id).resolve():
            report.skipped_paths.append(str(tenant_dir))
            continue

        await lock_tenant_or_skip(session, tenant_id, report)
        if report.last_tenant_locked != tenant_id:
            # A tenant directory with no matching tenant record cannot be
            # locked or reasoned about safely; report it, touch nothing.
            continue
        referenced: set[str] = set(
            (
                await session.execute(
                    select(DocumentModel.sha256).where(
                        DocumentModel.tenant_id == tenant_id
                    )
                )
            ).scalars()
        )
        report.tenants_scanned += 1

        deleted_for_tenant = 0
        for shard_dir in sorted(p for p in tenant_dir.iterdir() if p.is_dir()):
            if not _is_shard_dir(shard_dir.name):
                report.skipped_paths.append(str(shard_dir))
                continue
            for blob in sorted(shard_dir.iterdir()):
                if not blob.is_file():
                    report.skipped_paths.append(str(blob))
                    continue
                if not _is_digest_name(blob.name):
                    report.skipped_paths.append(str(blob))
                    continue
                report.scanned_blobs += 1
                digest = blob.name
                if digest in referenced:
                    report.referenced_blobs += 1
                    continue
                size = blob.stat().st_size
                try:
                    if storage_module.delete_document(
                        root=storage_root, tenant_id=tenant_id, sha256_hex=digest
                    ):
                        report.orphans_deleted += 1
                        report.orphan_bytes_reclaimed += size
                        deleted_for_tenant += 1
                except storage_module.DocumentStorageError as exc:
                    report.orphans_failed.append(f"{tenant_id}/{digest}: {exc}")
                except OSError as exc:
                    report.orphans_failed.append(f"{tenant_id}/{digest}: {exc}")

        # Missing-blob report: referenced digests with no file on disk.
        for digest in sorted(referenced):
            target = (tenant_dir / digest[:2] / digest).resolve()
            if not target.is_file():
                report.missing_blobs.append(f"{tenant_id}/{digest}")

        if deleted_for_tenant:
            session.add(
                AuditEventModel(
                    tenant_id=tenant_id,
                    actor=actor_email,
                    action="documents.reconciled",
                    detail={
                        "orphans_deleted": deleted_for_tenant,
                        "bytes_reclaimed": report.orphan_bytes_reclaimed,
                    },
                )
            )
        await session.commit()
    logger.info(
        "document reconciliation: %s orphans deleted, %s missing blobs reported",
        report.orphans_deleted,
        len(report.missing_blobs),
    )
    return report
