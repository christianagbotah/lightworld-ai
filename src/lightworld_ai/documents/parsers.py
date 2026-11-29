"""Document parsing (DIRECTIVE 006 Task 2) with honest capability labels.

Per supported type:

  * PDF  - text extraction page by page via pypdf; page count recorded.
  * DOCX - paragraphs + table cell text via python-docx.
  * XLSX - cell text per sheet via openpyxl (values stringified).
  * CSV  - stdlib csv with encoding detection fallback (utf-8 -> latin-1).
  * text - decoded verbatim.
  * image- metadata ONLY (dimensions when trivially decodable). NO OCR is
    claimed or simulated: until an OCR provider is configured the parsed
    text says so explicitly, and ``parser_kind`` stays ``image-metadata``.

Every parser returns a :class:`ParseOutcome` with the extracted text, a
parser kind, and notes. Parsing never throws into the caller: a failing
parser yields ``ok=False`` with a reason, so a broken upload is quarantined
as ``parse_failed`` rather than half-processed.
"""
from __future__ import annotations

import csv
import io
import struct
from dataclasses import dataclass, field

from lightworld_ai.documents.validation import DocumentKind


@dataclass
class ParseOutcome:
    ok: bool
    text: str = ""
    parser_kind: str = ""
    notes: list[str] = field(default_factory=list)
    reason: str = ""


def parse_document(kind: DocumentKind, payload: bytes) -> ParseOutcome:
    """Dispatch to the type-specific parser (never raises)."""
    try:
        if kind is DocumentKind.PDF:
            return _parse_pdf(payload)
        if kind is DocumentKind.DOCX:
            return _parse_docx(payload)
        if kind is DocumentKind.XLSX:
            return _parse_xlsx(payload)
        if kind is DocumentKind.CSV:
            return _parse_csv(payload)
        if kind is DocumentKind.TEXT:
            return _parse_text(payload)
        if kind is DocumentKind.IMAGE:
            return _parse_image(payload)
        return ParseOutcome(ok=False, reason=f"no parser for kind {kind}")
    except Exception as exc:
        return ParseOutcome(ok=False, reason=f"{type(exc).__name__}: {exc}")


def _parse_pdf(payload: bytes) -> ParseOutcome:
    try:
        from pypdf import PdfReader
    except ImportError as exc:  # pragma: no cover - dependency guarantee
        return ParseOutcome(ok=False, reason=f"pypdf unavailable: {exc}")
    reader = PdfReader(io.BytesIO(payload))
    if reader.is_encrypted:
        return ParseOutcome(
            ok=False,
            reason="encrypted PDFs are refused (no password handling)",
        )
    pages_text: list[str] = []
    for index, page in enumerate(reader.pages, start=1):
        extracted = page.extract_text() or ""
        pages_text.append(f"--- page {index} ---\n{extracted.strip()}")
    return ParseOutcome(
        ok=True,
        text="\n\n".join(pages_text).strip(),
        parser_kind="pdf-pypdf",
        notes=[f"pages: {len(reader.pages)}"],
    )


def _parse_docx(payload: bytes) -> ParseOutcome:
    try:
        import docx  # python-docx
    except ImportError as exc:  # pragma: no cover - dependency guarantee
        return ParseOutcome(ok=False, reason=f"python-docx unavailable: {exc}")
    document = docx.Document(io.BytesIO(payload))
    parts: list[str] = [p.text for p in document.paragraphs if p.text.strip()]
    for table in document.tables:
        for row in table.rows:
            cells = [cell.text.strip() for cell in row.cells if cell.text.strip()]
            if cells:
                parts.append("\t".join(cells))
    return ParseOutcome(
        ok=True,
        text="\n".join(parts).strip(),
        parser_kind="docx-python-docx",
        notes=[f"paragraphs: {len(document.paragraphs)}, tables: {len(document.tables)}"],
    )


def _parse_xlsx(payload: bytes) -> ParseOutcome:
    try:
        import openpyxl
    except ImportError as exc:  # pragma: no cover - dependency guarantee
        return ParseOutcome(ok=False, reason=f"openpyxl unavailable: {exc}")
    workbook = openpyxl.load_workbook(io.BytesIO(payload), data_only=True, read_only=True)
    sheet_parts: list[str] = []
    for sheet in workbook.worksheets:
        rows_text: list[str] = []
        for row in sheet.iter_rows(max_row=1000, max_col=100, values_only=True):
            cells = [str(value) for value in row if value is not None]
            if cells:
                rows_text.append("\t".join(cells))
        if rows_text:
            sheet_parts.append(f"--- sheet: {sheet.title} ---\n" + "\n".join(rows_text))
    workbook.close()
    return ParseOutcome(
        ok=True,
        text="\n\n".join(sheet_parts).strip(),
        parser_kind="xlsx-openpyxl",
        notes=[f"sheets: {len(workbook.worksheets)}"],
    )


def _parse_csv(payload: bytes) -> ParseOutcome:
    text, encoding_note = _decode_text(payload)
    rows: list[str] = []
    reader = csv.reader(io.StringIO(text))
    for row in reader:
        if row:
            rows.append("\t".join(cell.strip() for cell in row))
    return ParseOutcome(
        ok=True,
        text="\n".join(rows).strip(),
        parser_kind="csv-stdlib",
        notes=[encoding_note] if encoding_note else [],
    )


def _parse_text(payload: bytes) -> ParseOutcome:
    text, encoding_note = _decode_text(payload)
    return ParseOutcome(ok=True, text=text.strip(), parser_kind="text-utf8",
                        notes=[encoding_note] if encoding_note else [])


def _decode_text(payload: bytes) -> tuple[str, str]:
    try:
        return payload.decode("utf-8"), ""
    except UnicodeDecodeError:
        return payload.decode("latin-1"), "decoded as latin-1 fallback"


def _parse_image(payload: bytes) -> ParseOutcome:
    """Metadata-only image parsing. NO OCR: the honest label is part of the
    contract until an OCR provider is configured."""
    dimensions = _image_dimensions(payload)
    notes = ["no OCR provider configured; text extraction is NOT performed"]
    text = "[image document: text extraction unavailable - no OCR provider configured]"
    if dimensions is not None:
        width, height = dimensions
        notes.insert(0, f"dimensions: {width}x{height}")
        text = (
            f"[image document {width}x{height}: text extraction "
            "unavailable - no OCR provider configured]"
        )
    return ParseOutcome(ok=True, text=text, parser_kind="image-metadata", notes=notes)


def _image_dimensions(payload: bytes) -> tuple[int, int] | None:
    """Minimal header sniff for PNG/JPEG/GIF (no decoder dependency)."""
    if payload.startswith(b"\x89PNG\r\n\x1a\n") and len(payload) >= 24:
        width, height = struct.unpack(">II", payload[16:24])
        return int(width), int(height)
    if payload.startswith(b"GIF8") and len(payload) >= 10:
        width, height = struct.unpack("<HH", payload[6:10])
        return int(width), int(height)
    if payload.startswith(b"\xff\xd8\xff"):
        # JPEG: scan segment markers for SOF0/SOF2.
        index = 2
        while index + 9 < len(payload):
            if payload[index] != 0xFF:
                index += 1
                continue
            marker = payload[index + 1]
            if marker in (0xC0, 0xC2):
                height, width = struct.unpack(">HH", payload[index + 5 : index + 9])
                return int(width), int(height)
            if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7:
                index += 2
                continue
            if index + 3 < len(payload):
                segment_length = struct.unpack(">H", payload[index + 2 : index + 4])[0]
                index += 2 + segment_length
            else:
                break
    return None
