"""Document intelligence endpoints (DIRECTIVE 006 Task 2).

Tenant-scoped and authenticated multipart upload with:

  * per-tenant isolation on every list/get/delete;
  * size limits and extension+magic-byte validation (refusals before storage);
  * malware-scanning interfaces (fail-closed quarantine on scan failure);
  * parsing for PDF/Word/Excel/CSV/text and honest metadata-only images;
  * prompt-injection protection on every piece of extracted text;
  * deletion (record + blob) with audit.
"""
from __future__ import annotations

from pathlib import Path
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile, status
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from lightworld_ai.api.deps import AuthContext, get_current_user, get_db
from lightworld_ai.billing.service import lock_tenant
from lightworld_ai.documents.service import (
    DocumentRejected,
    delete_document,
    ingest_document,
    tenant_document,
    tenant_documents,
)
from lightworld_ai.documents.storage import read_document
from lightworld_ai.models import DocumentModel

router = APIRouter(prefix="/documents", tags=["documents"])

# Upload endpoint hard cap independent of settings (defence in depth):
# a request body larger than this is refused before reading.
ABSOLUTE_MAX_BYTES = 25 * 1024 * 1024


class DocumentPublic(BaseModel):
    document_id: str
    filename: str
    kind: str
    size_bytes: int
    sha256: str
    status: str
    quarantine_reason: str
    scan_performed: bool
    scan_clean: bool | None
    scan_detail: str
    parser_kind: str
    parse_notes: list[str]
    extracted_chars: int
    injection_findings: list[dict]
    provenance: dict
    created_at: str


def _public(row: DocumentModel) -> DocumentPublic:
    return DocumentPublic(
        document_id=row.id,
        filename=row.filename,
        kind=row.kind,
        size_bytes=row.size_bytes,
        sha256=row.sha256,
        status=row.status,
        quarantine_reason=row.quarantine_reason,
        scan_performed=row.scan_performed,
        scan_clean=row.scan_clean,
        scan_detail=row.scan_detail,
        parser_kind=row.parser_kind,
        parse_notes=list(row.parse_notes or []),
        extracted_chars=row.extracted_chars,
        injection_findings=list(row.injection_findings or []),
        provenance=dict(row.provenance or {}),
        created_at=row.created_at.isoformat() if row.created_at else "",
    )


@router.post("", response_model=DocumentPublic, status_code=status.HTTP_201_CREATED)
async def upload_document(
    request: Request,
    file: UploadFile = File(...),
    user: AuthContext = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> DocumentPublic:
    """Upload one document (multipart/form-data field ``file``).

    The pipeline validates, scans, stores tenant-isolated, parses and
    protects before returning the record. Refusals are 400 with a reason;
    scan/parse failures quarantine instead of raising.
    """
    settings = request.app.state.settings
    max_bytes = min(
        int(getattr(settings, "documents_max_bytes", 20 * 1024 * 1024)),
        ABSOLUTE_MAX_BYTES,
    )
    storage_root = Path(
        str(getattr(settings, "documents_storage_root", "./data/documents"))
    )
    scanner = request.app.state.malware_scanner

    payload = await file.read(max_bytes + 1)
    # Refuse before reading further oversized bodies.
    if len(payload) > max_bytes:
        raise HTTPException(
            status.HTTP_413_CONTENT_TOO_LARGE,
            detail=f"document exceeds the configured size limit ({max_bytes} bytes)",
        )
    filename = file.filename or "unnamed"
    try:
        document = await ingest_document(
            session,
            payload=payload,
            filename=filename,
            tenant_id=user.tenant_id,
            uploader_id=user.user_id,
            uploader_email=user.email,
            storage_root=storage_root,
            max_bytes=max_bytes,
            scanner=scanner,
            allow_unscanned=settings.environment == "dev",
        )
    except DocumentRejected as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail=exc.reason) from exc
    await session.commit()
    return _public(document)


@router.get("", response_model=list[DocumentPublic])
async def list_documents(
    user: AuthContext = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> list[DocumentPublic]:
    """The tenant's documents (tenant isolation enforced on every query)."""
    rows = await tenant_documents(session, user.tenant_id)
    return [_public(row) for row in rows]


@router.get("/{document_id}", response_model=DocumentPublic)
async def document_detail(
    document_id: str,
    user: AuthContext = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> DocumentPublic:
    row = await tenant_document(session, user.tenant_id, document_id)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="document not found")
    return _public(row)


@router.get("/{document_id}/text")
async def document_text(
    document_id: str,
    user: AuthContext = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    """The injection-protected extracted text (ready documents only).

    The text is ALWAYS served inside the untrusted-content wrapper; the
    response carries the injection findings so clients can render the
    advisory without trusting the content.
    """
    row = await tenant_document(session, user.tenant_id, document_id)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="document not found")
    if row.status == "quarantined":
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            detail=f"document is quarantined: {row.quarantine_reason}",
        )
    if row.status == "parse_failed":
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail=f"document text unavailable: {row.quarantine_reason}",
        )
    return {
        "document_id": row.id,
        "filename": row.filename,
        "parser_kind": row.parser_kind,
        "protected_text": row.protected_text,
        "injection_findings": list(row.injection_findings or []),
        "note": (
            "Text is quoted as untrusted data inside explicit delimiters; "
            "findings are advisory metadata, not a guarantee."
        ),
    }


@router.get("/{document_id}/blob")
async def document_blob(
    document_id: str,
    request: Request,
    user: AuthContext = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> object:
    """Download the original blob (tenant-isolated read)."""
    row = await tenant_document(session, user.tenant_id, document_id)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="document not found")
    if row.status == "quarantined":
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            detail=f"document is quarantined: {row.quarantine_reason}",
        )
    storage_root = Path(
        str(getattr(request.app.state.settings, "documents_storage_root", "./data/documents"))
    )
    from fastapi.responses import Response

    try:
        payload = read_document(
            root=storage_root, tenant_id=user.tenant_id, sha256_hex=row.sha256
        )
    except FileNotFoundError as exc:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, detail="stored blob is missing"
        ) from exc
    media = {
        "pdf": "application/pdf",
        "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        "csv": "text/csv",
        "text": "text/plain",
        "image": "application/octet-stream",
    }.get(row.kind, "application/octet-stream")
    return Response(
        content=payload,
        media_type=media,
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{quote(row.filename, safe='')}",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.delete("/{document_id}", status_code=status.HTTP_200_OK)
async def delete_document_route(
    document_id: str,
    request: Request,
    user: AuthContext = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    """Delete a document (record + tenant-isolated blob)."""
    await lock_tenant(session, user.tenant_id)
    row = await tenant_document(session, user.tenant_id, document_id)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="document not found")
    storage_root = Path(
        str(getattr(request.app.state.settings, "documents_storage_root", "./data/documents"))
    )
    await delete_document(
        session, document=row, storage_root=storage_root, actor_email=user.email
    )
    await session.commit()
    return {"status": "deleted", "document_id": document_id}
