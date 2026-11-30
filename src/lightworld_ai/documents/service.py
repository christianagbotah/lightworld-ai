"""Document intelligence orchestration (DIRECTIVE 006 Task 2).

Pipeline for every upload:

    size limit -> type validation (extension allowlist + magic bytes)
    -> malware scan (interface; failures quarantine)
    -> tenant-isolated content-addressed storage
    -> parsing (per type, honest capability labels)
    -> prompt-injection protection (detect + neutralize + wrap)
    -> persistence with immutable provenance

Tenant isolation: every list/get/delete filters on the authenticated
principal's tenant_id AND the blob path is derived under the tenant's
storage directory only.
"""
from __future__ import annotations

import logging
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from lightworld_ai.billing.service import lock_tenant
from lightworld_ai.documents import injection as injection_module
from lightworld_ai.documents import storage as storage_module
from lightworld_ai.documents.validation import (
    MalwareScanner,
    check_document_type,
)
from lightworld_ai.models import AuditEventModel, DocumentModel

logger = logging.getLogger(__name__)


class DocumentRejected(Exception):
    """The upload was refused before storage (validation/size)."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


async def ingest_document(
    session: AsyncSession,
    *,
    payload: bytes,
    filename: str,
    tenant_id: str,
    uploader_id: str,
    uploader_email: str,
    storage_root: Path,
    max_bytes: int,
    scanner: MalwareScanner,
    allow_unscanned: bool = True,
) -> DocumentModel:
    """Run the full ingest pipeline for one upload.

    Raises :class:`DocumentRejected` for validation/size refusals (nothing
    is stored in that case). Malware-scan failures and parse failures do NOT
    raise: they quarantine the stored record (fail-closed containment).
    """
    # 1. size limit (before anything else touches the payload)
    try:
        storage_module.validate_size(payload, max_bytes)
    except storage_module.DocumentTooLargeError as exc:
        raise DocumentRejected(str(exc)) from exc
    except storage_module.DocumentStorageError as exc:
        raise DocumentRejected(str(exc)) from exc

    # 2. type pinning: allowlist extension + magic bytes must agree
    check = check_document_type(filename, payload)
    if not check.ok or check.kind is None:
        raise DocumentRejected(check.reason)

    # 3. malware scan via the configured interface (fail-closed)
    verdict = scanner.scan(payload)
    if verdict.performed and verdict.clean is False:
        # Contain the threat: record + quarantine, never parse, never serve.
        document = DocumentModel(
            id=str(uuid4()),
            tenant_id=tenant_id,
            uploader_id=uploader_id,
            filename=filename[:255],
            declared_extension=_extension_of(filename),
            kind=check.kind.value,
            size_bytes=len(payload),
            sha256=storage_module.content_sha256(payload),
            status="quarantined",
            quarantine_reason=f"malware scan flagged: {', '.join(verdict.signatures)}",
            scan_performed=True,
            scan_clean=False,
            scan_detail=verdict.detail[:512],
            provenance=_provenance(verdict, scanner),
        )
        session.add(document)
        session.add(
            AuditEventModel(
                tenant_id=tenant_id,
                actor=uploader_email,
                action="documents.quarantined",
                detail={
                    "document_id": document.id,
                    "scanner": verdict.scanner,
                    "signatures": verdict.signatures,
                },
            )
        )
        await session.flush()
        return document
    if not (verdict.performed and verdict.clean is True) and (
        scanner.name != "none" or not allow_unscanned
    ):
        # Any incomplete verdict from a configured scanner quarantines.
        document = DocumentModel(
            id=str(uuid4()),
            tenant_id=tenant_id,
            uploader_id=uploader_id,
            filename=filename[:255],
            declared_extension=_extension_of(filename),
            kind=check.kind.value,
            size_bytes=len(payload),
            sha256=storage_module.content_sha256(payload),
            status="quarantined",
            quarantine_reason=(
                "malware scanner unreachable (fail-closed)"
                if "unreachable" in verdict.detail
                else "malware scan did not return a clean verdict (fail-closed)"
            ),
            scan_performed=False,
            scan_clean=None,
            scan_detail=verdict.detail[:512],
            provenance=_provenance(verdict, scanner),
        )
        session.add(document)
        session.add(
            AuditEventModel(
                tenant_id=tenant_id,
                actor=uploader_email,
                action="documents.quarantined",
                detail={"document_id": document.id, "reason": "scan-not-clean"},
            )
        )
        await session.flush()
        return document

    # 4. tenant-isolated content-addressed storage
    await lock_tenant(session, tenant_id)
    digest = storage_module.store_document(
        payload, root=storage_root, tenant_id=tenant_id, max_bytes=max_bytes
    )

    # 5. parsing in an ISOLATED WORKER PROCESS (DIRECTIVE 008 Task 7):
    #    a parser crash/hang/bomb can never take down the API process -
    #    the failure surfaces as an honest quarantined outcome instead.
    from lightworld_ai.documents.isolation import isolated_parser

    outcome = await isolated_parser().parse(check.kind, payload)

    # 6. prompt-injection protection over the extracted text
    findings: list[dict] = []
    protected_text = ""
    if outcome.ok and outcome.text:
        neutralized, removed, truncated = injection_module.neutralize(outcome.text)
        findings = injection_module.detect_injection_patterns(outcome.text)
        protected_text = injection_module.wrap_untrusted(filename[:255], neutralized)
        parse_notes = list(outcome.notes)
        if removed > 0:
            parse_notes.append(f"neutralized characters removed: {removed}")
        if truncated:
            parse_notes.append("extracted text truncated at the cap")
    else:
        parse_notes = list(outcome.notes)

    document = DocumentModel(
        id=str(uuid4()),
        tenant_id=tenant_id,
        uploader_id=uploader_id,
        filename=filename[:255],
        declared_extension=_extension_of(filename),
        kind=check.kind.value,
        size_bytes=len(payload),
        sha256=digest,
        status="ready" if outcome.ok else "parse_failed",
        quarantine_reason="" if outcome.ok else f"parse failed: {outcome.reason[:480]}",
        scan_performed=verdict.performed,
        scan_clean=verdict.clean if verdict.performed else None,
        scan_detail=verdict.detail[:512],
        parser_kind=outcome.parser_kind,
        parse_notes=parse_notes,
        extracted_chars=len(protected_text),
        injection_findings=findings,
        protected_text=protected_text,
        provenance={
            **_provenance(verdict, scanner),
            "parser_kind": outcome.parser_kind,
            "parse_ok": outcome.ok,
            "parse_reason": outcome.reason,
            "injection_findings_count": len(findings),
            "ingested_at": datetime.now(UTC).isoformat(),
            "uploader_id": uploader_id,
        },
    )
    session.add(document)
    session.add(
        AuditEventModel(
            tenant_id=tenant_id,
            actor=uploader_email,
            action="documents.ingested",
            detail={
                "document_id": document.id,
                "kind": check.kind.value,
                "size_bytes": len(payload),
                "sha256": digest,
                "scan_performed": verdict.performed,
                "injection_findings": len(findings),
            },
        )
    )
    await session.flush()
    return document


def _extension_of(filename: str) -> str:
    name = filename.strip().lower()
    dot = name.rfind(".")
    return name[dot:] if dot > 0 else ""


def _provenance(verdict, scanner) -> dict:  # type: ignore[no-untyped-def]
    return {
        "scanner": scanner.name,
        "scan_performed": verdict.performed,
        "scan_clean": verdict.clean,
        "scan_detail": verdict.detail,
    }


async def tenant_documents(
    session: AsyncSession, tenant_id: str, *, limit: int = 100
) -> list[DocumentModel]:
    result = await session.execute(
        select(DocumentModel)
        .where(DocumentModel.tenant_id == tenant_id)
        .order_by(DocumentModel.created_at.desc())
        .limit(limit)
    )
    return list(result.scalars())


async def tenant_document(
    session: AsyncSession, tenant_id: str, document_id: str
) -> DocumentModel | None:
    row = await session.get(DocumentModel, document_id)
    if row is None or row.tenant_id != tenant_id:
        return None
    return row


async def delete_document(
    session: AsyncSession,
    *,
    document: DocumentModel,
    storage_root: Path,
    actor_email: str,
) -> None:
    """Commit metadata deletion before collecting an unreferenced blob.

    A failed cleanup can leave an orphan, but cannot destroy a referenced
    blob. The tenant lock serializes PostgreSQL uploads and collection.
    """
    tenant_id, digest = document.tenant_id, document.sha256
    await session.delete(document)
    session.add(
        AuditEventModel(
            tenant_id=document.tenant_id,
            actor=actor_email,
            action="documents.deleted",
            detail={"document_id": document.id, "filename": document.filename},
        )
    )
    await session.commit()
    await lock_tenant(session, tenant_id)
    remaining = await session.execute(
        select(DocumentModel.id).where(
            DocumentModel.tenant_id == tenant_id,
            DocumentModel.sha256 == digest,
            DocumentModel.status != "quarantined",
        ).limit(1)
    )
    if remaining.scalar_one_or_none() is None:
        try:
            storage_module.delete_document(
                root=storage_root, tenant_id=tenant_id, sha256_hex=digest
            )
        except OSError:
            logger.exception("document blob cleanup failed; orphan reconciliation required")
    await session.commit()
