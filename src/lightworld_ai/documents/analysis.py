"""Document analysis interfaces (DIRECTIVE 007 Task 2).

Two strictly separated capability tiers, labelled on every response:

  * DETERMINISTIC analysis - real computation over the parsed text or the
    stored spreadsheet, no model involved:

      - extractive summary (frequency-scored sentence selection);
      - document comparison (structural deltas, word-level Jaccard overlap,
        capped unified diff);
      - structured extraction (CSV/XLSX rows -> typed column statistics);
      - spreadsheet calculations (cached values, formula inventory,
        formula-vs-cached mismatches);
      - keyword lookup over extracted text (retrieval-style matching).

  * MODEL-GATED interfaces - the request/response shape exists, but a
    model-powered capability that has no wired provider is returned as
    UNAVAILABLE with the concrete reason. Nothing here simulates
    model-generated output (anti-fabrication contract).

Every deterministic result carries its ``method`` label so clients can
render "deterministic analysis" honestly instead of implying AI output.
"""
from __future__ import annotations

import io
import math
import re
import statistics
from dataclasses import dataclass, field

from lightworld_ai.documents.parsers import ParseLimits, guard_zip_container

# ---------------------------------------------------------------------------
# shared text helpers
# ---------------------------------------------------------------------------

_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+|[\n\r]+")
_WORD = re.compile(r"[0-9A-Za-z\u00c0-\u024f']+")

STOPWORDS = frozenset(
    """a an and are as at be been being but by for from has have if in into is
    it its of on or per that the their there these this to was were will with
    you your we our they he she i not no do does did done can could should
    would may might must than then them his her him us so such only also very
    just about above after again all am any because before below between both
    down during each few more most other over own same some under until up
    while what when where which who why how""".split()
)

MAX_SUMMARY_SENTENCES = 6
MAX_SENTENCE_CHARS = 600
MAX_DIFF_CHARS = 2_000
MAX_STRUCTURED_ROWS = 5_000
MAX_STRUCTURED_COLS = 64
MAX_FORMULA_ENTRIES = 200


class CapabilityUnavailable(Exception):
    """A model-gated capability has no wired provider (honest refusal)."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def split_sentences(text: str) -> list[str]:
    candidates = [s.strip() for s in _SENTENCE_SPLIT.split(text)]
    return [s for s in candidates if s and len(s) <= MAX_SENTENCE_CHARS]


_UNWRAP_RE = re.compile(
    r"begin-untrusted-content\r?\n(.*?)\r?\nend-untrusted-content", re.DOTALL
)


def unwrap_protected(protected_text: str) -> str:
    """Return the quoted document content from inside the untrusted wrapper.

    The wrapper itself stays the prompt boundary for any model consumption;
    deterministic analysis computes over the quoted inner content so wrapper
    scaffolding does not pollute sentence scoring or diffs. If the markers
    are absent (defensive), the full text is returned unchanged.
    """
    match = _UNWRAP_RE.search(protected_text)
    return match.group(1) if match else protected_text


def _words(text: str) -> list[str]:
    return [w.lower() for w in _WORD.findall(text)]


def _content_terms(text: str) -> list[str]:
    return [w for w in _words(text) if w not in STOPWORDS and len(w) > 1]


# ---------------------------------------------------------------------------
# deterministic extractive summary
# ---------------------------------------------------------------------------


@dataclass
class SummaryResult:
    sentences: list[str] = field(default_factory=list)
    method: str = "deterministic-extractive-v1"
    note: str = ""
    computed: bool = True


def extractive_summary(text: str, max_sentences: int = MAX_SUMMARY_SENTENCES) -> SummaryResult:
    """Frequency-scored extractive summary over the parsed document text.

    Deterministic: sentence selection by normalized term frequency in the
    ORIGINAL document order. This is explicitly NOT model abstractive
    summarization - the note says so on every result.
    """
    note = (
        "Extractive summary computed deterministically (term-frequency "
        "sentence scoring); it is NOT model-generated abstractive summarization."
    )
    sentences = split_sentences(text)
    if not sentences:
        return SummaryResult(
            note="no extractable sentences; summary not computed",
            computed=False,
        )
    frequencies: dict[str, int] = {}
    for word in _content_terms(text):
        frequencies[word] = frequencies.get(word, 0) + 1
    if not frequencies:
        return SummaryResult(
            sentences=sentences[:max_sentences],
            note=note + " Document had no content terms; first sentences returned.",
        )

    def _score(sentence: str) -> float:
        terms = _content_terms(sentence)
        if not terms:
            return 0.0
        return sum(frequencies.get(t, 0) for t in terms) / math.sqrt(len(terms))

    ranked = sorted(range(len(sentences)), key=lambda i: _score(sentences[i]), reverse=True)
    chosen = sorted(ranked[:max_sentences])
    return SummaryResult(
        sentences=[sentences[i] for i in chosen],
        note=note,
    )


# ---------------------------------------------------------------------------
# deterministic document comparison
# ---------------------------------------------------------------------------


def compare_documents(
    *,
    text_a: str,
    text_b: str,
    meta_a: dict,
    meta_b: dict,
) -> dict:
    """Structural + lexical comparison of two parsed documents.

    Deterministic output: metadata deltas, word-level Jaccard overlap, key
    term membership deltas and a capped unified diff. No model interpretation
    of the difference is provided - the numbers and the diff speak for
    themselves.
    """
    import difflib

    words_a = set(_words(text_a))
    words_b = set(_words(text_b))
    union = words_a | words_b
    overlap = words_a & words_b
    jaccard = (len(overlap) / len(union)) if union else 0.0
    terms_a = set(_content_terms(text_a))
    terms_b = set(_content_terms(text_b))
    diff = difflib.unified_diff(
        text_a.splitlines(), text_b.splitlines(),
        fromfile=str(meta_a.get("filename", "document-a")),
        tofile=str(meta_b.get("filename", "document-b")),
        lineterm="",
        n=1,
    )
    diff_text = "\n".join(diff)
    truncated = len(diff_text) > MAX_DIFF_CHARS
    if truncated:
        diff_text = diff_text[:MAX_DIFF_CHARS]
    return {
        "method": "deterministic-comparison-v1",
        "documents": {
            "a": meta_a,
            "b": meta_b,
        },
        "same_kind": meta_a.get("kind") == meta_b.get("kind"),
        "size_delta_bytes": int(meta_b.get("size_bytes", 0)) - int(meta_a.get("size_bytes", 0)),
        "extracted_chars": {
            "a": len(text_a),
            "b": len(text_b),
        },
        "word_overlap": {
            "jaccard": round(jaccard, 4),
            "shared_terms": len(terms_a & terms_b),
            "only_in_a": sorted(list(terms_a - terms_b))[:50],
            "only_in_b": sorted(list(terms_b - terms_a))[:50],
        },
        "unified_diff": {
            "excerpt": diff_text,
            "truncated": truncated,
        },
        "note": (
            "Structural and lexical comparison computed deterministically; "
            "differences are reported as data, not interpreted by a model."
        ),
    }


# ---------------------------------------------------------------------------
# structured extraction + spreadsheet calculations
# ---------------------------------------------------------------------------


def _numeric_stats(values: list[float]) -> dict:
    if not values:
        return {"count": 0}
    return {
        "count": len(values),
        "sum": round(sum(values), 6),
        "min": round(min(values), 6),
        "max": round(max(values), 6),
        "mean": round(statistics.fmean(values), 6),
    }


def _classify_columns(
    rows: list[dict], headers: list[str]
) -> dict[str, dict]:
    columns: dict[str, dict] = {}
    for header in headers:
        numeric: list[float] = []
        textual = 0
        for row in rows:
            value = row.get(header)
            if value is None or value == "":
                continue
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                numeric.append(float(value))
                continue
            try:
                numeric.append(float(str(value)))
            except ValueError:
                textual += 1
        if numeric and textual == 0:
            columns[header] = {"dtype": "numeric", "stats": _numeric_stats(numeric)}
        else:
            columns[header] = {"dtype": "text", "non_empty": textual + len(numeric)}
    return columns


def _csv_rows(payload: bytes) -> tuple[list[str], list[dict], bool]:
    import csv as csv_module

    try:
        decoded = payload.decode("utf-8")
        encoding_note = ""
    except UnicodeDecodeError:
        decoded = payload.decode("latin-1")
        encoding_note = "decoded as latin-1 fallback"
    reader = csv_module.reader(io.StringIO(decoded))
    headers: list[str] = []
    rows: list[dict] = []
    truncated = False
    for index, raw in enumerate(reader):
        cells = [c.strip() for c in raw]
        if index == 0:
            headers = cells or ["column-1"]
            continue
        if len(rows) >= MAX_STRUCTURED_ROWS:
            truncated = True
            break
        row: dict = {}
        for col_index, header in enumerate(headers[:MAX_STRUCTURED_COLS]):
            row[header] = cells[col_index] if col_index < len(cells) else None
        rows.append(row)
    return headers, rows, truncated or (encoding_note != "")


def _xlsx_rows(payload: bytes, limits: ParseLimits) -> dict:
    bomb = guard_zip_container(payload, limits)
    if bomb:
        raise CapabilityUnavailable(f"spreadsheet refused by archive guard: {bomb}")
    import openpyxl

    workbook = openpyxl.load_workbook(io.BytesIO(payload), data_only=True, read_only=True)
    sheets: dict[str, dict] = {}
    try:
        for sheet in workbook.worksheets:
            headers: list[str] = []
            rows: list[dict] = []
            truncated = False
            for row_index, raw in enumerate(
                sheet.iter_rows(
                    max_row=MAX_STRUCTURED_ROWS + 1,
                    max_col=MAX_STRUCTURED_COLS,
                    values_only=True,
                )
            ):
                cells = list(raw)
                if row_index == 0:
                    headers = [f"col-{i + 1}" if c is None else str(c) for i, c in enumerate(cells)]
                    continue
                if len(rows) >= MAX_STRUCTURED_ROWS:
                    truncated = True
                    break
                row = {}
                for col_index, header in enumerate(headers[:MAX_STRUCTURED_COLS]):
                    row[header] = cells[col_index] if col_index < len(cells) else None
                rows.append(row)
            sheets[sheet.title] = {
                "headers": headers,
                "row_count": len(rows),
                "truncated": truncated,
                "columns": _classify_columns(rows, headers),
            }
    finally:
        workbook.close()
    return sheets


def extract_structured(kind: str, payload: bytes, limits: ParseLimits = ParseLimits()) -> dict:
    """Structured data analysis for CSV and XLSX documents.

    Returns typed column analysis (numeric stats or text membership) per
    table. Other kinds raise :class:`CapabilityUnavailable` - there is no
    honest way to extract tables from PDF/DOCX/image parsing here.
    """
    if kind == "csv":
        headers, rows, truncated = _csv_rows(payload)
        return {
            "method": "deterministic-structured-extraction-v1",
            "kind": kind,
            "headers": headers,
            "row_count": len(rows),
            "truncated": truncated,
            "columns": _classify_columns(rows, headers),
            "note": (
                "Column statistics computed deterministically over the raw "
                "tabular data; no model interpretation is involved."
            ),
        }
    if kind == "xlsx":
        sheets = _xlsx_rows(payload, limits)
        return {
            "method": "deterministic-structured-extraction-v1",
            "kind": kind,
            "sheets": sheets,
            "note": (
                "Per-sheet column statistics computed deterministically with "
                "row/column caps; no model interpretation is involved."
            ),
        }
    raise CapabilityUnavailable(
        f"structured extraction is implemented for csv/xlsx documents only "
        f"(document kind is {kind!r}); no table model is available"
    )


def spreadsheet_calculations(payload: bytes, limits: ParseLimits = ParseLimits()) -> dict:
    """Real spreadsheet calculation analysis for XLSX.

    Reads the workbook twice: cached computed values (``data_only=True``)
    and raw formulas (``data_only=False``). Reports per-sheet numeric
    statistics, the formula inventory (capped) and cells where a formula
    exists but no cached value is stored - computed with openpyxl, no
    model involved.
    """
    bomb = guard_zip_container(payload, limits)
    if bomb:
        raise CapabilityUnavailable(f"spreadsheet refused by archive guard: {bomb}")
    import openpyxl

    values_wb = openpyxl.load_workbook(io.BytesIO(payload), data_only=True, read_only=True)
    formulas_wb = openpyxl.load_workbook(io.BytesIO(payload), data_only=False, read_only=True)
    try:
        sheets: dict[str, dict] = {}
        for sheet_v, sheet_f in zip(values_wb.worksheets, formulas_wb.worksheets, strict=False):
            numeric_values: list[float] = []
            cell_count = 0
            formulas: list[dict] = []
            missing_cached = 0
            for row_v, row_f in zip(
                sheet_v.iter_rows(
                    max_row=limits.xlsx_rows_per_sheet,
                    max_col=limits.xlsx_cols_per_sheet,
                    values_only=True,
                ),
                sheet_f.iter_rows(
                    max_row=limits.xlsx_rows_per_sheet,
                    max_col=limits.xlsx_cols_per_sheet,
                    values_only=True,
                ),
                strict=False,
            ):
                for col_index, (v_cell, f_cell) in enumerate(zip(row_v, row_f, strict=False)):
                    if v_cell is None and f_cell is None:
                        continue
                    cell_count += 1
                    if isinstance(v_cell, (int, float)) and not isinstance(v_cell, bool):
                        numeric_values.append(float(v_cell))
                    f_repr = str(f_cell) if f_cell is not None else ""
                    if f_repr.startswith("="):
                        if len(formulas) < MAX_FORMULA_ENTRIES:
                            formulas.append(
                                {
                                    "cell": f"r{len(formulas)}c{col_index}",
                                    "formula": f_repr[:200],
                                    "cached_value": v_cell,
                                }
                            )
                        if v_cell is None:
                            missing_cached += 1
            sheets[sheet_v.title] = {
                "scanned_cells": cell_count,
                "numeric_stats": _numeric_stats(numeric_values),
                "formula_count_reported": len(formulas),
                "formulas": formulas,
                "formulas_without_cached_value": missing_cached,
                "capped": (
                    sheet_v.max_row is not None
                    and int(sheet_v.max_row) > limits.xlsx_rows_per_sheet
                ),
            }
        return {
            "method": "deterministic-spreadsheet-calculations-v1",
            "kind": "xlsx",
            "sheets": sheets,
            "note": (
                "Cached values and formulas read directly from the workbook "
                "with openpyxl (values pass + formula pass); statistics are "
                "deterministic. No model-generated numbers are involved. "
                "Rows beyond the scan caps are not analysed."
            ),
        }
    finally:
        values_wb.close()
        formulas_wb.close()


# ---------------------------------------------------------------------------
# question-answering interfaces
# ---------------------------------------------------------------------------


def keyword_lookup(question: str, protected_text: str, max_matches: int = 5) -> dict:
    """Deterministic keyword retrieval over the extracted document text.

    Scores sentences by question-term overlap. Honest contract: this is
    retrieval-style matching over parsed text, NOT model question-answering;
    the answer is a ranked list of matching passages, never generated prose.
    """
    note = (
        "Deterministic keyword lookup over the extracted text; NOT model "
        "question-answering. No model QA provider is wired, so no generated "
        "answer is produced."
    )
    question_terms = [t for t in _content_terms(question)]
    if not question_terms or not protected_text.strip():
        return {
            "method": "deterministic-keyword-lookup-v1",
            "matches": [],
            "question_terms": question_terms,
            "note": note + " No matching terms or no extractable text.",
        }
    scored: list[tuple[float, str]] = []
    for sentence in split_sentences(protected_text):
        sentence_terms = set(_words(sentence))
        overlap = sum(1 for t in question_terms if t in sentence_terms)
        if overlap:
            scored.append((overlap / math.sqrt(len(question_terms)), sentence))
    scored.sort(key=lambda pair: pair[0], reverse=True)
    matches = [
        {"score": round(score, 4), "excerpt": sentence[:400]}
        for score, sentence in scored[:max_matches]
    ]
    return {
        "method": "deterministic-keyword-lookup-v1",
        "question_terms": question_terms,
        "matches": matches,
        "model_qa": {
            "available": False,
            "reason": (
                "no model-powered document QA provider is configured; "
                "returning deterministic keyword matches only"
            ),
        },
        "note": note,
    }


def model_document_answer(*question: str, **kwargs: object) -> dict:
    """The model-powered QA interface slot. NEVER simulated.

    Until a real document-QA provider is wired into the application state,
    every call refuses honestly. When one is wired later, this function is
    replaced by provider-backed logic and the response will carry the
    provider identity - nothing else may answer in its place.
    """
    raise CapabilityUnavailable(
        "model-powered document question-answering is not available: no "
        "document-QA provider is configured on this deployment. The "
        "deterministic keyword lookup is available and honestly labelled."
    )
