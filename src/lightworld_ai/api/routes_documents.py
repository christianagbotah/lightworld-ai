"""Document intelligence endpoints (DIRECTIVE 006 Task 2, extended in
DIRECTIVE 007 Task 2).

Tenant-scoped and authenticated multipart upload with:

  * per-tenant isolation on every list/get/delete;
  * size limits and extension+magic-byte validation (refusals before storage);
  * malware-scanning interfaces (fail-closed quarantine on scan failure);
  * parsing for PDF/Word/Excel/CSV/text and honest metadata-only images;
  * prompt-injection protection on every piece of extracted text;
  * deletion (record + blob) with audit;
  * DETERMINISTIC analysis endpoints (summary / compare / structured
    extraction / spreadsheet calculations / keyword lookup) - every response
    carries its method label, and model-powered analysis is returned as
    UNAVAILABLE with a concrete reason instead of being simulated.
"""
from __future__ import annotations

from pathlib import Path
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from lightworld_ai.api.deps import AuthContext, get_current_user, get_db
from lightworld_ai.billing.service import lock_tenant
from lightworld_ai.documents import analysis as analysis_module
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


# ---------------------------------------------------------------------------
# DIRECTIVE 007 Task 2: deterministic analysis endpoints.
# ---------------------------------------------------------------------------


def _ready_document(
    row: DocumentModel | None, document_id: str
) -> DocumentModel:
    """Tenant-checked, non-quarantined document or a precise HTTP error."""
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
    return row


def _document_meta(row: DocumentModel) -> dict[str, object]:
    return {
        "document_id": row.id,
        "filename": row.filename,
        "kind": row.kind,
        "size_bytes": row.size_bytes,
        "sha256": row.sha256,
        "parser_kind": row.parser_kind,
    }


async def _document_payload(
    request: Request, row: DocumentModel, tenant_id: str
) -> bytes:
    storage_root = Path(
        str(getattr(request.app.state.settings, "documents_storage_root", "./data/documents"))
    )
    try:
        return read_document(root=storage_root, tenant_id=tenant_id, sha256_hex=row.sha256)
    except FileNotFoundError as exc:
        raise HTTPException(
            status.HTTP_409_CONFLICT, detail="stored blob is missing"
        ) from exc


@router.post("/{document_id}/summary")
async def document_summary(
    document_id: str,
    user: AuthContext = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    """Deterministic extractive summary over the parsed document text.

    Honest labels: the result is term-frequency sentence selection computed
    over the extracted text; NO model summarization is simulated.
    """
    row = _ready_document(
        await tenant_document(session, user.tenant_id, document_id), document_id
    )
    if not (row.protected_text or "").strip():
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail="no extractable text for this document kind",
        )
    text = analysis_module.unwrap_protected(row.protected_text)
    result = analysis_module.extractive_summary(text)
    return {
        "document_id": row.id,
        "summary": result.sentences,
        "method": result.method,
        "computed": result.computed,
        "note": result.note,
    }


class CompareRequest(BaseModel):
    other_document_id: str = Field(min_length=1)


@router.post("/{document_id}/compare")
async def document_compare(
    document_id: str,
    body: CompareRequest,
    user: AuthContext = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    """Deterministic comparison of two tenant documents."""
    row = _ready_document(
        await tenant_document(session, user.tenant_id, document_id), document_id
    )
    other = _ready_document(
        await tenant_document(session, user.tenant_id, body.other_document_id),
        body.other_document_id,
    )
    if not (row.protected_text or "").strip() or not (other.protected_text or "").strip():
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail="comparison requires two documents with extractable text",
        )
    result = analysis_module.compare_documents(
        text_a=analysis_module.unwrap_protected(row.protected_text),
        text_b=analysis_module.unwrap_protected(other.protected_text),
        meta_a=_document_meta(row),
        meta_b=_document_meta(other),
    )
    return result


@router.get("/{document_id}/structured")
async def document_structured(
    document_id: str,
    request: Request,
    user: AuthContext = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    """Structured data analysis (CSV/XLSX; other kinds refuse honestly)."""
    row = _ready_document(
        await tenant_document(session, user.tenant_id, document_id), document_id
    )
    try:
        payload = await _document_payload(request, row, user.tenant_id)
        return analysis_module.extract_structured(row.kind, payload)
    except analysis_module.CapabilityUnavailable as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, detail=exc.reason) from exc


@router.get("/{document_id}/spreadsheet")
async def document_spreadsheet(
    document_id: str,
    request: Request,
    user: AuthContext = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    """Spreadsheet calculation analysis (cached values, formulas, mismatches)."""
    row = _ready_document(
        await tenant_document(session, user.tenant_id, document_id), document_id
    )
    if row.kind != "xlsx":
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail=(
                "spreadsheet calculation analysis is implemented for xlsx "
                f"documents only (document kind is {row.kind!r})"
            ),
        )
    try:
        payload = await _document_payload(request, row, user.tenant_id)
        return analysis_module.spreadsheet_calculations(payload)
    except analysis_module.CapabilityUnavailable as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, detail=exc.reason) from exc


class QuestionRequest(BaseModel):
    question: str = Field(min_length=1, max_length=2000)


@router.post("/{document_id}/question")
async def document_question(
    document_id: str,
    body: QuestionRequest,
    request: Request,
    user: AuthContext = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    """Document question answering over verified tenant content.

    DIRECTIVE 009 Task 4: the deployment's wired inference runtime (the
    chat provider - deterministic in development, the verified local
    open-weight serving in production configuration) answers WITH the
    document's verified text as evidence context; the citation guard
    validates grounding and citations against exactly that document.
    The deterministic keyword lookup remains in the response as
    labelled supporting evidence. When no provider is wired the QA
    result is honestly unavailable instead of fabricated.
    """
    row = _ready_document(
        await tenant_document(session, user.tenant_id, document_id), document_id
    )
    if not (row.protected_text or "").strip():
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail="no extractable text for this document kind",
        )
    text = analysis_module.unwrap_protected(row.protected_text)
    lookup = analysis_module.keyword_lookup(body.question, text)

    from lightworld_ai.documents.qa import answer_document_question, document_chunk

    provider = getattr(request.app.state, "chat_provider", None)
    if provider is None:
        return {
            "document_id": row.id,
            **lookup,
            "model_qa": {
                "available": False,
                "reason": "no inference provider is wired on this deployment",
            },
        }
    qa = await answer_document_question(
        provider,
        question=body.question,
        chunks=[document_chunk(row)],
    )
    return {
        "document_id": row.id,
        "keyword_lookup": {
            "matches": lookup["matches"],
            "question_terms": lookup["question_terms"],
        },
        "model_qa": qa,
    }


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
