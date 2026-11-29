"""Document parsing (DIRECTIVE 006 Task 2, hardened in DIRECTIVE 007 Task 2)
with honest capability labels.

Per supported type:

  * PDF  - text extraction page by page via pypdf; page count recorded.
  * DOCX - paragraphs + table cell text via python-docx.
  * XLSX - cell text per sheet via openpyxl (values stringified).
  * CSV  - stdlib csv with encoding detection fallback (utf-8 -> latin-1).
  * text - decoded verbatim.
  * image- metadata ONLY (dimensions when trivially decodable). NO OCR is
    claimed or simulated: until an OCR provider is configured the parsed
    text says so explicitly, and ``parser_kind`` stays ``image-metadata``.

DIRECTIVE 007 hardening (bounded parsing):

  * Every parser runs under explicit :class:`ParseLimits` - page caps,
    paragraph caps, row/col caps and total extracted-text caps. Truncation
    is recorded honestly in ``ParseOutcome.notes``, never silent.
  * Compressed Office documents (DOCX/XLSX are ZIP containers) are pre-scanned
    before any parser touches them: entry-count, total-uncompressed-size and
    per-entry compression-ratio guards refuse decompression bombs BEFORE
    memory is allocated. Nested archives are refused outright.
  * Parsing is a bounded, synchronous, deterministic workload: no shell, no
    network, no subprocess - isolated to this module's pure functions.

Every parser returns a :class:`ParseOutcome` with the extracted text, a
parser kind, and notes. Parsing never throws into the caller: a failing
parser yields ``ok=False`` with a reason, so a broken or hostile upload is
quarantined as ``parse_failed`` rather than half-processed.
"""
from __future__ import annotations

import csv
import io
import struct
import zipfile
from dataclasses import dataclass, field

from lightworld_ai.documents.validation import DocumentKind

# Module-level default limits (overridable per call for tests/operators).
MAX_TOTAL_TEXT_CHARS = 2_000_000
MAX_PAGE_CHARS = 100_000
MAX_PDF_PAGES = 2_000
MAX_DOCX_PARAGRAPHS = 50_000
MAX_XLSX_ROWS_PER_SHEET = 5_000
MAX_XLSX_COLS_PER_SHEET = 64
MAX_CSV_ROWS = 100_000
# Decompression-bomb guards for ZIP-based formats (DOCX/XLSX):
MAX_ZIP_ENTRIES = 10_000
MAX_ZIP_UNCOMPRESSED_BYTES = 256 * 1024 * 1024  # 256 MiB total
MAX_ZIP_RATIO = 600  # per-entry uncompressed/compressed ratio
ZIP_NESTED_SUFFIXES = (".zip", ".docx", ".xlsx", ".jar", ".gz", ".bz2", ".xz")


@dataclass(frozen=True)
class ParseLimits:
    """Resource bounds for one parse call (fail-closed against bombs)."""

    total_text_chars: int = MAX_TOTAL_TEXT_CHARS
    page_chars: int = MAX_PAGE_CHARS
    pdf_pages: int = MAX_PDF_PAGES
    docx_paragraphs: int = MAX_DOCX_PARAGRAPHS
    xlsx_rows_per_sheet: int = MAX_XLSX_ROWS_PER_SHEET
    xlsx_cols_per_sheet: int = MAX_XLSX_COLS_PER_SHEET
    csv_rows: int = MAX_CSV_ROWS
    zip_entries: int = MAX_ZIP_ENTRIES
    zip_uncompressed_bytes: int = MAX_ZIP_UNCOMPRESSED_BYTES
    zip_ratio: int = MAX_ZIP_RATIO

    def __post_init__(self) -> None:
        for name in (
            "total_text_chars",
            "page_chars",
            "pdf_pages",
            "docx_paragraphs",
            "xlsx_rows_per_sheet",
            "xlsx_cols_per_sheet",
            "csv_rows",
            "zip_entries",
            "zip_uncompressed_bytes",
            "zip_ratio",
        ):
            value = getattr(self, name)
            if not isinstance(value, int) or isinstance(value, bool) or value <= 0:
                raise ValueError(f"ParseLimits.{name} must be a positive integer")


DEFAULT_LIMITS = ParseLimits()


@dataclass
class ParseOutcome:
    ok: bool
    text: str = ""
    parser_kind: str = ""
    notes: list[str] = field(default_factory=list)
    reason: str = ""


def parse_document(
    kind: DocumentKind, payload: bytes, limits: ParseLimits = DEFAULT_LIMITS
) -> ParseOutcome:
    """Dispatch to the type-specific parser (never raises)."""
    try:
        if kind is DocumentKind.PDF:
            return _parse_pdf(payload, limits)
        if kind is DocumentKind.DOCX:
            return _parse_docx(payload, limits)
        if kind is DocumentKind.XLSX:
            return _parse_xlsx(payload, limits)
        if kind is DocumentKind.CSV:
            return _parse_csv(payload, limits)
        if kind is DocumentKind.TEXT:
            return _parse_text(payload, limits)
        if kind is DocumentKind.IMAGE:
            return _parse_image(payload)
        return ParseOutcome(ok=False, reason=f"no parser for kind {kind}")
    except Exception as exc:
        return ParseOutcome(ok=False, reason=f"{type(exc).__name__}: {exc}")


def guard_zip_container(payload: bytes, limits: ParseLimits) -> str | None:
    """Pre-scan a ZIP container for decompression bombs BEFORE parsing.

    Returns ``None`` when the payload is not a ZIP (nothing to guard) or is
    within bounds; otherwise returns a refusal reason. Guards:

      * entry count cap (a million tiny entries exhausts file tables);
      * total uncompressed size cap (memory exhaustion);
      * per-entry compression-ratio cap (classic 42-to-1+ zip bombs);
      * zero-compressed-size entries with non-trivial size (undefined ratio);
      * nested archives (recursive bomb amplification), refused outright.
    """
    if not payload.startswith(b"PK\x03\x04"):
        return None
    try:
        archive = zipfile.ZipFile(io.BytesIO(payload))
    except zipfile.BadZipFile as exc:
        return f"corrupt ZIP container refused: {exc}"
    try:
        infos = archive.infolist()
        if len(infos) > limits.zip_entries:
            return (
                f"archive entry count {len(infos)} exceeds the parsing limit "
                f"({limits.zip_entries}); refused"
            )
        total_uncompressed = 0
        for info in infos:
            if info.is_dir():
                continue
            name_lower = info.filename.lower()
            if name_lower.endswith(ZIP_NESTED_SUFFIXES):
                return (
                    f"nested archive entry {info.filename!r} refused "
                    "(decompression-bomb amplification vector)"
                )
            compressed = max(int(info.compress_size), 1)
            uncompressed = int(info.file_size)
            total_uncompressed += uncompressed
            if total_uncompressed > limits.zip_uncompressed_bytes:
                return (
                    f"archive expands beyond the total uncompressed limit "
                    f"({limits.zip_uncompressed_bytes} bytes); refused"
                )
            if uncompressed > 1024 and (
                uncompressed // compressed > limits.zip_ratio
            ):
                return (
                    f"entry {info.filename!r} has a compression ratio above "
                    f"{limits.zip_ratio}; refused as a probable decompression bomb"
                )
    finally:
        archive.close()
    return None


def _truncate(text: str, cap: int, notes: list[str], label: str) -> str:
    if len(text) > cap:
        notes.append(f"{label} truncated at the {cap}-character limit")
        return text[:cap]
    return text


def _parse_pdf(payload: bytes, limits: ParseLimits) -> ParseOutcome:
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
    page_count = len(reader.pages)
    if page_count > limits.pdf_pages:
        return ParseOutcome(
            ok=False,
            reason=(
                f"PDF page count {page_count} exceeds the parsing limit "
                f"({limits.pdf_pages}); refused"
            ),
            notes=[f"pages declared: {page_count}"],
        )
    notes: list[str] = [f"pages: {page_count}"]
    pages_text: list[str] = []
    extracted_total = 0
    truncated = False
    for index, page in enumerate(reader.pages, start=1):
        if extracted_total >= limits.total_text_chars:
            truncated = True
            break
        extracted = page.extract_text() or ""
        remaining = limits.total_text_chars - extracted_total
        page_budget = min(limits.page_chars, remaining)
        if len(extracted) > page_budget:
            extracted = extracted[:page_budget]
            truncated = True
        extracted_total += len(extracted)
        pages_text.append(f"--- page {index} ---\n{extracted.strip()}")
    if truncated:
        notes.append(
            "extraction stopped at the parse limits "
            f"({limits.pdf_pages} pages / {limits.page_chars} per page / "
            f"{limits.total_text_chars} total); content beyond the cap was "
            "NOT extracted"
        )
    return ParseOutcome(
        ok=True,
        text="\n\n".join(pages_text).strip(),
        parser_kind="pdf-pypdf",
        notes=notes,
    )


def _parse_docx(payload: bytes, limits: ParseLimits) -> ParseOutcome:
    bomb = guard_zip_container(payload, limits)
    if bomb:
        return ParseOutcome(ok=False, reason=bomb)
    try:
        import docx  # python-docx
    except ImportError as exc:  # pragma: no cover - dependency guarantee
        return ParseOutcome(ok=False, reason=f"python-docx unavailable: {exc}")
    document = docx.Document(io.BytesIO(payload))
    notes: list[str] = []
    parts: list[str] = []
    counted = 0
    truncated = False
    for paragraph in document.paragraphs:
        if counted >= limits.docx_paragraphs:
            truncated = True
            break
        counted += 1
        if paragraph.text.strip():
            parts.append(paragraph.text)
    for table in document.tables:
        for row in table.rows:
            cells = [cell.text.strip() for cell in row.cells if cell.text.strip()]
            if cells:
                parts.append("\t".join(cells))
    if truncated:
        notes.append(
            f"paragraph iteration stopped at the {limits.docx_paragraphs}-"
            "paragraph limit; content beyond the cap was NOT extracted"
        )
    text = "\n".join(parts)
    text = _truncate(text, limits.total_text_chars, notes, "extracted text")
    notes.append(
        f"paragraphs: {min(len(document.paragraphs), limits.docx_paragraphs)}, "
        f"tables: {len(document.tables)}"
    )
    return ParseOutcome(ok=True, text=text.strip(), parser_kind="docx-python-docx",
                        notes=notes)


def _parse_xlsx(payload: bytes, limits: ParseLimits) -> ParseOutcome:
    bomb = guard_zip_container(payload, limits)
    if bomb:
        return ParseOutcome(ok=False, reason=bomb)
    try:
        import openpyxl
    except ImportError as exc:  # pragma: no cover - dependency guarantee
        return ParseOutcome(ok=False, reason=f"openpyxl unavailable: {exc}")
    workbook = openpyxl.load_workbook(io.BytesIO(payload), data_only=True, read_only=True)
    sheet_parts: list[str] = []
    for sheet in workbook.worksheets:
        rows_text: list[str] = []
        for row in sheet.iter_rows(
            max_row=limits.xlsx_rows_per_sheet,
            max_col=limits.xlsx_cols_per_sheet,
            values_only=True,
        ):
            cells = [str(value) for value in row if value is not None]
            if cells:
                rows_text.append("\t".join(cells))
        if rows_text:
            sheet_parts.append(f"--- sheet: {sheet.title} ---\n" + "\n".join(rows_text))
    truncated = any(
        sheet.max_row is not None and int(sheet.max_row) > limits.xlsx_rows_per_sheet
        for sheet in workbook.worksheets
    )
    if truncated:
        sheet_parts.append(
            f"[row scan capped at {limits.xlsx_rows_per_sheet} rows per "
            f"sheet / {limits.xlsx_cols_per_sheet} columns; content beyond "
            "the cap was NOT extracted]"
        )
    workbook.close()
    text = "\n\n".join(sheet_parts).strip()
    notes: list[str] = []
    text = _truncate(text, limits.total_text_chars, notes, "extracted text")
    return ParseOutcome(
        ok=True,
        text=text,
        parser_kind="xlsx-openpyxl",
        notes=notes,
    )


def _parse_csv(payload: bytes, limits: ParseLimits) -> ParseOutcome:
    text, encoding_note = _decode_text(payload)
    notes = [encoding_note] if encoding_note else []
    rows: list[str] = []
    reader = csv.reader(io.StringIO(text))
    truncated = False
    for row in reader:
        if len(rows) >= limits.csv_rows:
            truncated = True
            break
        if row:
            rows.append("\t".join(cell.strip() for cell in row))
    if truncated:
        notes.append(
            f"row scan stopped at the {limits.csv_rows}-row limit; rows "
            "beyond the cap were NOT extracted"
        )
    text = "\n".join(rows)
    text = _truncate(text, limits.total_text_chars, notes, "extracted text")
    return ParseOutcome(
        ok=True, text=text.strip(), parser_kind="csv-stdlib", notes=notes
    )


def _parse_text(payload: bytes, limits: ParseLimits) -> ParseOutcome:
    text, encoding_note = _decode_text(payload)
    notes = [encoding_note] if encoding_note else []
    text = _truncate(text, limits.total_text_chars, notes, "document text")
    return ParseOutcome(ok=True, text=text.strip(), parser_kind="text-utf8",
                        notes=notes)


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
