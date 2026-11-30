"""DIRECTIVE 007 Task 2: document intelligence completion regressions.

Covers:
  * bounded parsing - PDF page caps, text/CSV truncation caps, and the
    decompression-bomb guards (compression ratio, entry count, nested
    archives) BEFORE any parser allocates memory;
  * deterministic analysis - extractive summary, document comparison,
    structured extraction with column statistics, spreadsheet calculation
    analysis (cached values vs formulas), keyword lookup - each carrying
    its honest method label;
  * model-gated honesty - document QA refuses with a concrete reason and
    NEVER fabricates a generated answer;
  * orphaned blob reconciliation - unreferenced blobs deleted, referenced
    blobs kept, missing blobs reported, unknown tenant directories left
    untouched, platform-admin authorization enforced.
"""
from __future__ import annotations

import hashlib
import io
import zipfile

import pytest
from httpx import AsyncClient
from tests.conftest import provision_platform_admin, register_and_login
from tests.test_documents import _pdf_bytes, _upload

from lightworld_ai.documents.analysis import (
    CapabilityUnavailable,
    compare_documents,
    extract_structured,
    extractive_summary,
    keyword_lookup,
    model_document_answer,
    spreadsheet_calculations,
    unwrap_protected,
)
from lightworld_ai.documents.parsers import ParseLimits, parse_document
from lightworld_ai.documents.validation import DocumentKind

# ---------------------------------------------------------------------------
# fixture builders
# ---------------------------------------------------------------------------


def _csv_bytes(rows: int = 3) -> bytes:
    lines = ["region,output"]
    for index in range(rows):
        lines.append(f"region-{index},{100 + index}")
    return ("\n".join(lines) + "\n").encode()


def _zip_bytes(entries: dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, payload in entries.items():
            archive.writestr(name, payload)
    return buffer.getvalue()


def _bomb_zip() -> bytes:
    """A classic ratio bomb: ~2 MiB of 'A' compresses to a few hundred bytes."""
    return _zip_bytes({"huge.xml": b"A" * 2_000_000})


def _nested_zip() -> bytes:
    return _zip_bytes({"inner.zip": b"PK\x03\x04-not-really-but-suffix-decides"})


def _multipage_pdf(pages: int) -> bytes:
    from pypdf import PdfWriter

    writer = PdfWriter()
    for _ in range(pages):
        writer.add_blank_page(width=72, height=72)
    buffer = io.BytesIO()
    writer.write(buffer)
    return buffer.getvalue()


def _xlsx_with_formula() -> bytes:
    import openpyxl

    workbook = openpyxl.Workbook()
    sheet = workbook.active
    assert sheet is not None
    sheet["A1"] = 10
    sheet["A2"] = 20
    sheet["A3"] = 30
    sheet["B1"] = "=SUM(A1:A3)"
    sheet["B2"] = "label"
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


# ---------------------------------------------------------------------------
# bounded parsing (decompression bombs + memory caps)
# ---------------------------------------------------------------------------


class TestBoundedParsing:
    def test_zip_ratio_bomb_refused(self) -> None:
        outcome = parse_document(DocumentKind.XLSX, _bomb_zip())
        assert not outcome.ok
        assert "decompression bomb" in outcome.reason or "ratio" in outcome.reason

    def test_nested_archive_refused(self) -> None:
        outcome = parse_document(DocumentKind.DOCX, _nested_zip())
        assert not outcome.ok
        assert "nested archive" in outcome.reason

    def test_zip_entry_count_cap(self) -> None:
        payload = _zip_bytes({f"part{n}.xml": b"x" for n in range(5)})
        outcome = parse_document(
            DocumentKind.XLSX, payload, ParseLimits(zip_entries=2)
        )
        assert not outcome.ok
        assert "entry count" in outcome.reason

    def test_guard_passes_then_parser_fails_cleanly_on_non_workbook_zip(self) -> None:
        """A small in-bounds archive passes the guards; the xlsx parser then
        reports the (honest) parse failure instead of raising."""
        payload = _zip_bytes({"meta.xml": b"<xml/>" * 10})
        outcome = parse_document(DocumentKind.XLSX, payload)
        assert not outcome.ok

    def test_pdf_page_cap_refused(self) -> None:
        payload = _multipage_pdf(4)
        outcome = parse_document(DocumentKind.PDF, payload, ParseLimits(pdf_pages=2))
        assert not outcome.ok
        assert "page count" in outcome.reason

    def test_pdf_within_cap_parses(self) -> None:
        payload = _multipage_pdf(2)
        outcome = parse_document(DocumentKind.PDF, payload, ParseLimits(pdf_pages=5))
        assert outcome.ok
        assert outcome.parser_kind == "pdf-pypdf"

    def test_text_total_char_cap_truncates_honestly(self) -> None:
        payload = b"word " * 20_000  # ~100k chars
        limits = ParseLimits(total_text_chars=1_000)
        outcome = parse_document(DocumentKind.TEXT, payload, limits)
        assert outcome.ok
        assert len(outcome.text) <= 1_000
        assert any("truncated" in note for note in outcome.notes)

    def test_csv_row_cap_truncates_honestly(self) -> None:
        payload = _csv_bytes(rows=10)
        limits = ParseLimits(csv_rows=3)
        outcome = parse_document(DocumentKind.CSV, payload, limits)
        assert outcome.ok
        assert any("row limit" in note for note in outcome.notes)

    def test_parse_limits_reject_non_positive(self) -> None:
        with pytest.raises(ValueError):
            ParseLimits(pdf_pages=0)
        with pytest.raises(ValueError):
            ParseLimits(total_text_chars=-5)


# ---------------------------------------------------------------------------
# deterministic analysis
# ---------------------------------------------------------------------------


class TestDeterministicAnalysis:
    def test_extractive_summary_labels_and_orders(self) -> None:
        text = (
            "Ghana cocoa output rose sharply in 2024. "
            "The cocoa board credited better rainfall patterns. "
            "Farmers in the Eastern Region reported higher yields. "
            "Cocoa remains Ghana's largest agricultural export."
        )
        result = extractive_summary(text, max_sentences=2)
        assert result.computed
        assert result.method == "deterministic-extractive-v1"
        assert len(result.sentences) == 2
        assert all(sentence in text for sentence in result.sentences)
        assert "NOT model" in result.note

    def test_summary_without_sentences_is_honest(self) -> None:
        result = extractive_summary("   \n\n  ")
        assert not result.computed
        assert result.sentences == []

    def test_compare_documents_overlap_and_diff(self) -> None:
        meta = {"filename": "a", "kind": "text", "size_bytes": 100}
        meta_b = {"filename": "b", "kind": "text", "size_bytes": 120}
        result = compare_documents(
            text_a="Ghana exports cocoa and gold.",
            text_b="Ghana exports cocoa, gold and bauxite.",
            meta_a=meta,
            meta_b=meta_b,
        )
        assert result["method"] == "deterministic-comparison-v1"
        assert 0.0 <= result["word_overlap"]["jaccard"] <= 1.0
        assert "bauxite" in result["word_overlap"]["only_in_b"]
        assert result["unified_diff"]["excerpt"]
        assert result["size_delta_bytes"] == 20

    def test_structured_csv_column_statistics(self) -> None:
        result = extract_structured("csv", _csv_bytes(rows=4))
        assert result["method"] == "deterministic-structured-extraction-v1"
        assert result["kind"] == "csv"
        assert result["headers"] == ["region", "output"]
        assert result["row_count"] == 4
        output_column = result["columns"]["output"]
        assert output_column["dtype"] == "numeric"
        assert output_column["stats"]["sum"] == 100 + 101 + 102 + 103
        assert result["columns"]["region"]["dtype"] == "text"

    def test_structured_refuses_other_kinds_honestly(self) -> None:
        with pytest.raises(CapabilityUnavailable) as excinfo:
            extract_structured("pdf", _pdf_bytes())
        assert "csv/xlsx" in str(excinfo.value)

    def test_spreadsheet_calculations_values_and_formulas(self) -> None:
        result = spreadsheet_calculations(_xlsx_with_formula())
        assert result["method"] == "deterministic-spreadsheet-calculations-v1"
        sheets = result["sheets"]
        assert sheets
        first = next(iter(sheets.values()))
        stats = first["numeric_stats"]
        assert stats["count"] == 3
        assert stats["sum"] == 60
        assert stats["mean"] == 20
        assert first["formula_count_reported"] == 1
        assert first["formulas"][0]["formula"].startswith("=SUM")
        # The openpyxl writer stores no cached result for formulas: the
        # mismatch must be REPORTED, not invented.
        assert first["formulas_without_cached_value"] == 1
        assert "model-generated numbers" in result["note"]

    def test_spreadsheet_refuses_bomb(self) -> None:
        with pytest.raises(CapabilityUnavailable) as excinfo:
            spreadsheet_calculations(_bomb_zip())
        assert "guard" in str(excinfo.value)

    def test_keyword_lookup_ranks_and_labels(self) -> None:
        text = (
            "The parliament passed the budget in December. "
            "The opposition walked out of the vote. "
            "Budget analysts warned about the deficit."
        )
        result = keyword_lookup("budget vote parliament", text)
        assert result["method"] == "deterministic-keyword-lookup-v1"
        assert result["matches"], "overlapping sentences must match"
        assert result["model_qa"]["available"] is False
        assert "NOT model" in result["note"]

    def test_keyword_lookup_empty_is_honest(self) -> None:
        result = keyword_lookup("quantum entanglement", "plain text only")
        assert result["matches"] == []
        assert result["model_qa"]["available"] is False

    def test_model_document_answer_never_simulates(self) -> None:
        with pytest.raises(CapabilityUnavailable) as excinfo:
            model_document_answer(question="anything")
        assert "not available" in str(excinfo.value)

    def test_unwrap_protected_extracts_quoted_content(self) -> None:
        wrapped = (
            "<<< UNTRUSTED DOCUMENT CONTENT >>>\n"
            "begin-untrusted-content\n"
            "inner document text\n"
            "end-untrusted-content\n"
        )
        assert unwrap_protected(wrapped) == "inner document text"
        assert unwrap_protected("no markers here") == "no markers here"


# ---------------------------------------------------------------------------
# analysis API endpoints (tenant-scoped)
# ---------------------------------------------------------------------------


class TestAnalysisEndpoints:
    async def test_summary_compare_question_flow(self, client: AsyncClient) -> None:
        headers = await register_and_login(client, "analysis-1@example.com")
        first = await _upload(
            client, headers, "a.txt", b"The budget passed. The vote was close."
        )
        assert first.status_code == 201, first.text
        first_id = first.json()["document_id"]
        second = await _upload(
            client, headers, "b.txt", b"The budget failed. The vote was deferred."
        )
        second_id = second.json()["document_id"]

        summary = await client.post(f"/api/v1/documents/{first_id}/summary", headers=headers)
        assert summary.status_code == 200, summary.text
        body = summary.json()
        assert body["method"] == "deterministic-extractive-v1"
        assert body["summary"]

        compare = await client.post(
            f"/api/v1/documents/{first_id}/compare",
            json={"other_document_id": second_id},
            headers=headers,
        )
        assert compare.status_code == 200, compare.text
        assert compare.json()["word_overlap"]["jaccard"] >= 0.0

        question = await client.post(
            f"/api/v1/documents/{first_id}/question",
            json={"question": "budget vote"},
            headers=headers,
        )
        assert question.status_code == 200, question.text
        qbody = question.json()
        # DIRECTIVE 009 Task 4: the wired provider answers with the
        # document's verified content; the keyword matches remain as
        # labelled supporting evidence.
        assert qbody["model_qa"]["available"] is True
        assert qbody["model_qa"]["method"] == "model-document-qa-v1"
        assert qbody["model_qa"]["consistent"] is True
        assert "deterministic" not in qbody["model_qa"]["method"]
        assert qbody["keyword_lookup"]["matches"]

    async def test_structured_and_spreadsheet_endpoints(self, client: AsyncClient) -> None:
        headers = await register_and_login(client, "analysis-2@example.com")
        csv_doc = await _upload(client, headers, "data.csv", _csv_bytes(rows=3))
        csv_id = csv_doc.json()["document_id"]
        structured = await client.get(
            f"/api/v1/documents/{csv_id}/structured", headers=headers
        )
        assert structured.status_code == 200, structured.text
        assert structured.json()["kind"] == "csv"

        xlsx_doc = await _upload(client, headers, "book.xlsx", _xlsx_with_formula())
        assert xlsx_doc.status_code == 201, xlsx_doc.text
        xlsx_id = xlsx_doc.json()["document_id"]
        calc = await client.get(
            f"/api/v1/documents/{xlsx_id}/spreadsheet", headers=headers
        )
        assert calc.status_code == 200, calc.text
        calc_body = calc.json()
        assert calc_body["kind"] == "xlsx"
        first_sheet = next(iter(calc_body["sheets"].values()))
        assert first_sheet["numeric_stats"]["sum"] == 60

        # Spreadsheet analysis refuses non-xlsx documents honestly.
        refused = await client.get(
            f"/api/v1/documents/{csv_id}/spreadsheet", headers=headers
        )
        assert refused.status_code == 409

        # Structured analysis refuses text documents honestly.
        text_doc = await _upload(client, headers, "notes.txt", b"just text")
        text_id = text_doc.json()["document_id"]
        refused2 = await client.get(
            f"/api/v1/documents/{text_id}/structured", headers=headers
        )
        assert refused2.status_code == 409

    async def test_parse_failed_document_analysis_conflicts(self, client: AsyncClient) -> None:
        headers = await register_and_login(client, "analysis-3@example.com")
        broken = await _upload(
            client, headers, "broken.pdf", b"%PDF-1.4 definitely not a real pdf body"
        )
        assert broken.status_code == 201, broken.text
        body = broken.json()
        assert body["status"] == "parse_failed"
        doc_id = body["document_id"]
        summary = await client.post(f"/api/v1/documents/{doc_id}/summary", headers=headers)
        assert summary.status_code == 409

    async def test_tenant_isolation_on_analysis(self, client: AsyncClient) -> None:
        owner = await register_and_login(client, "analysis-owner@example.com")
        doc = await _upload(client, owner, "private.txt", b"private tenant content")
        doc_id = doc.json()["document_id"]
        intruder = await register_and_login(client, "analysis-intruder@example.com")
        summary = await client.post(f"/api/v1/documents/{doc_id}/summary", headers=intruder)
        question = await client.post(
            f"/api/v1/documents/{doc_id}/question",
            json={"question": "content"},
            headers=intruder,
        )
        structured = await client.get(
            f"/api/v1/documents/{doc_id}/structured", headers=intruder
        )
        for response in (summary, question, structured):
            assert response.status_code == 404


# ---------------------------------------------------------------------------
# orphaned blob reconciliation
# ---------------------------------------------------------------------------


def _orphan_blob(root, tenant_id: str, payload: bytes) -> str:
    digest = hashlib.sha256(payload).hexdigest()
    target = root / "tenants" / tenant_id / digest[:2] / digest
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(payload)
    return digest


async def _tenant_id_of(app, email: str) -> str:
    from sqlalchemy import select

    from lightworld_ai.models import UserModel

    factory = app.state.session_factory
    async with factory() as session:
        user = (
            await session.execute(select(UserModel).where(UserModel.email == email))
        ).scalar_one()
        return user.tenant_id


class TestOrphanReconciliation:
    async def test_reconcile_deletes_orphans_keeps_references(
        self, app, client: AsyncClient, test_settings
    ) -> None:
        from pathlib import Path

        owner = await register_and_login(client, "reconcile-owner@example.com")
        doc = await _upload(client, owner, "keep.txt", b"referenced blob payload")
        assert doc.status_code == 201, doc.text
        tenant_id = await _tenant_id_of(app, "reconcile-owner@example.com")
        root = Path(str(test_settings.documents_storage_root))

        referenced_digest = doc.json()["sha256"]
        orphan_digest = _orphan_blob(root, tenant_id, b"orphaned leftover bytes")
        ghost_dir = root / "tenants" / "ghost-tenant"
        _orphan_blob(root, "ghost-tenant", b"ghost bytes")

        admin_headers = await provision_platform_admin(
            app, client, "reconcile-admin@example.com"
        )
        response = await client.post(
            "/api/v1/admin/documents/reconcile", headers=admin_headers
        )
        assert response.status_code == 200, response.text
        report = response.json()
        assert report["orphans_deleted"] == 1
        assert report["scanned_blobs"] >= 2
        assert report["referenced_blobs"] >= 1
        assert any("ghost-tenant" in skipped for skipped in report["skipped_paths"])
        assert report["missing_blobs"] == []

        # The referenced blob survived; the orphan is gone.
        assert (
            root / "tenants" / tenant_id / referenced_digest[:2] / referenced_digest
        ).is_file()
        assert not (
            root / "tenants" / tenant_id / orphan_digest[:2] / orphan_digest
        ).exists()
        assert ghost_dir.is_dir(), "unknown tenant directories are never touched"

    async def test_reconcile_requires_platform_admin(self, client: AsyncClient) -> None:
        headers = await register_and_login(client, "reconcile-user@example.com")
        response = await client.post("/api/v1/admin/documents/reconcile", headers=headers)
        assert response.status_code == 403

    async def test_reconcile_reports_missing_blobs(
        self, app, client: AsyncClient, test_settings
    ) -> None:
        from pathlib import Path

        owner = await register_and_login(client, "missing-owner@example.com")
        doc = await _upload(client, owner, "gone.txt", b"blob that will disappear")
        tenant_id = await _tenant_id_of(app, "missing-owner@example.com")
        root = Path(str(test_settings.documents_storage_root))
        digest = doc.json()["sha256"]
        (root / "tenants" / tenant_id / digest[:2] / digest).unlink()

        admin_headers = await provision_platform_admin(
            app, client, "missing-admin@example.com"
        )
        response = await client.post(
            "/api/v1/admin/documents/reconcile", headers=admin_headers
        )
        assert response.status_code == 200, response.text
        report = response.json()
        assert any(digest in missing for missing in report["missing_blobs"])
