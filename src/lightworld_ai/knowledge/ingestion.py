"""Document ingestion pipeline for the Ghana National Knowledge Engine.

DIRECTIVE 005 Task 3. Implements the unblocked knowledge-engineering steps
inside one fail-closed workflow:

  * **Document parsing** - plain text, Markdown and HTML (stdlib
    ``html.parser``; no new dependencies, no external services). Parser
    output is normalized text plus a machine-readable parse report.
  * **Duplicate detection** - exact duplicates by normalized-text sha256 and
    near duplicates by 8-gram shingle Jaccard similarity, both within the
    incoming batch and against the source's existing chunks.
  * **Knowledge indexing** - deterministic chunking (sentence-aware packing
    with a hard cap) plus embeddings from the provider-independent
    ``EmbeddingProvider`` abstraction (deterministic hashing embedder by
    default; a real embedding provider plugs in behind the same interface).
  * **Source provenance and versioning** - every ingestion records an
    immutable ``ingestion_events`` row: content sha256, parser kind, chunk
    counts, duplicate counts, quarantine flags and reasons, operator and
    timestamp. Re-ingesting different content bumps the source
    ``content_version``; identical content is a no-op.
  * **Source freshness tracking** - ``refreshed_at`` is updated on every
    accepted ingestion and ``freshness_label`` classifies staleness
    (fresh / aging / stale / never refreshed) for admin and citation
    surfaces.
  * **Quarantine** - unparseable, empty, oversized or fully duplicated
    documents are quarantined with reasons and are NEVER indexed.

The pipeline is offline and deterministic; it never fetches anything from
the network. Ingestion is an explicitly permissioned platform-admin
operation (see the routes in ``api/routes_admin.py``); the retriever's
fail-closed permission contract continues to govern what can ever be
served to users.
"""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from html import unescape
from html.parser import HTMLParser
from typing import Literal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from lightworld_ai.gateway.base import EmbeddingProvider
from lightworld_ai.models import AuditEventModel, SourceChunkModel, SourceModel

DocumentKind = Literal["text", "markdown", "html"]

SUPPORTED_KINDS: tuple[str, ...] = ("text", "markdown", "html")

MAX_DOCUMENT_CHARS = 400_000
MAX_CHUNK_CHARS = 1200
MIN_CHUNK_CHARS = 40

# Freshness thresholds (days since refreshed_at).
FRESH_DAYS = 30
AGING_DAYS = 180

_DUPLICATE_JACCARD_THRESHOLD = 0.8
_SHINGLE_SIZE = 5


class IngestionError(ValueError):
    """Refused ingestion: the document can never be indexed as-is."""


@dataclass(frozen=True)
class ParseReport:
    kind: DocumentKind
    text: str
    characters: int


class _HTMLTextExtractor(HTMLParser):
    """Extract visible text, dropping script/style and preserving blocks."""

    _SKIP = frozenset({"script", "style", "noscript", "template"})
    _BLOCK = frozenset(
        {"p", "div", "section", "article", "li", "tr", "br", "h1", "h2", "h3", "h4", "h5", "h6"}
    )

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._chunks: list[str] = []
        self._skip_depth = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in self._SKIP:
            self._skip_depth += 1
        elif tag in self._BLOCK:
            self._chunks.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in self._SKIP and self._skip_depth > 0:
            self._skip_depth -= 1
        elif tag in self._BLOCK:
            self._chunks.append("\n")

    def handle_data(self, data: str) -> None:
        if self._skip_depth == 0 and data.strip():
            self._chunks.append(data)

    def text(self) -> str:
        raw = "".join(self._chunks)
        return _normalize_whitespace(unescape(raw))


def _normalize_whitespace(text: str) -> str:
    return re.sub(r"[ \t]+", " ", re.sub(r"\n{3,}", "\n\n", text)).strip()


def parse_document(kind: DocumentKind, raw: str) -> ParseReport:
    """Parse a raw document payload to normalized text. Fails closed."""
    if kind not in SUPPORTED_KINDS:
        raise IngestionError(f"unsupported document kind: {kind}")
    if not isinstance(raw, str):
        raise IngestionError("document payload must be text")
    if len(raw) > MAX_DOCUMENT_CHARS:
        raise IngestionError(
            f"document exceeds maximum of {MAX_DOCUMENT_CHARS} characters"
        )
    if kind == "html":
        extractor = _HTMLTextExtractor()
        extractor.feed(raw)
        extractor.close()
        text = extractor.text()
    else:
        text = _normalize_whitespace(raw)
    if not text:
        raise IngestionError("parsed document is empty")
    return ParseReport(kind=kind, text=text, characters=len(text))


_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+")
_PARAGRAPH_SPLIT = re.compile(r"\n{2,}")


def chunk_document(text: str, max_chars: int = MAX_CHUNK_CHARS) -> list[str]:
    """Deterministic sentence-aware chunking with a hard size cap."""
    paragraphs = [p.strip() for p in _PARAGRAPH_SPLIT.split(text) if p.strip()]
    chunks: list[str] = []
    for paragraph in paragraphs:
        sentences = [s.strip() for s in _SENTENCE_SPLIT.split(paragraph) if s.strip()]
        current: list[str] = []
        current_len = 0
        for sentence in sentences:
            overflow = len(sentence) > max_chars
            would_exceed = current_len + len(sentence) + 1 > max_chars
            if (would_exceed or overflow) and current:
                chunks.append(" ".join(current))
                current, current_len = [], 0
            if overflow:
                # A single over-long sentence is split on word boundaries.
                words = sentence.split(" ")
                piece: list[str] = []
                piece_len = 0
                for word in words:
                    if piece_len + len(word) + 1 > max_chars and piece:
                        chunks.append(" ".join(piece))
                        piece, piece_len = [], 0
                    piece.append(word)
                    piece_len += len(word) + 1
                if piece:
                    chunks.append(" ".join(piece))
                continue
            current.append(sentence)
            current_len += len(sentence) + 1
        if current:
            chunks.append(" ".join(current))
    return [c for c in chunks if len(c.strip()) >= MIN_CHUNK_CHARS] or [
        text[:max_chars]
    ]


def _shingles(text: str) -> set[str]:
    tokens = re.findall(r"[\w']+", text.lower())
    if len(tokens) < _SHINGLE_SIZE:
        return {" ".join(tokens)} if tokens else set()
    return {
        " ".join(tokens[i : i + _SHINGLE_SIZE])
        for i in range(len(tokens) - _SHINGLE_SIZE + 1)
    }


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


@dataclass
class DuplicateReport:
    exact_duplicates: list[int] = field(default_factory=list)
    near_duplicates: list[int] = field(default_factory=list)

    @property
    def total(self) -> int:
        return len(self.exact_duplicates) + len(self.near_duplicates)


def detect_duplicates(
    new_chunks: list[str], existing: list[str]
) -> DuplicateReport:
    """Exact (sha256) and near-duplicate (shingle Jaccard) detection.

    ``existing`` is the set of chunk texts already stored for the source.
    """
    report = DuplicateReport()
    existing_hashes = {_sha256(c) for c in existing}
    existing_shingles = [_shingles(c) for c in existing]
    seen_in_batch: set[str] = set()
    seen_shingles: list[set[str]] = []
    for index, chunk in enumerate(new_chunks):
        digest = _sha256(chunk)
        if digest in existing_hashes or digest in seen_in_batch:
            report.exact_duplicates.append(index)
            continue
        shingles = _shingles(chunk)
        duplicated = False
        for prior in existing_shingles + seen_shingles:
            if not shingles or not prior:
                continue
            union = len(shingles | prior)
            if union and len(shingles & prior) / union >= _DUPLICATE_JACCARD_THRESHOLD:
                duplicated = True
                break
        if duplicated:
            report.near_duplicates.append(index)
            continue
        seen_in_batch.add(digest)
        seen_shingles.append(shingles)
    return report


def freshness_label(
    refreshed_at: datetime | None, now: datetime | None = None
) -> str:
    """Classify source freshness from the last accepted refresh."""
    if refreshed_at is None:
        return "never refreshed"
    if refreshed_at.tzinfo is None:
        # SQLite returns naive datetimes; treat them as UTC storage values.
        refreshed_at = refreshed_at.replace(tzinfo=UTC)
    now = now or datetime.now(UTC)
    delta = now - refreshed_at
    days = delta.days if delta.days > 0 else 0
    if days <= FRESH_DAYS:
        return "fresh"
    if days <= AGING_DAYS:
        return "aging"
    return "stale"


def next_content_version(current: str) -> str:
    """Deterministically bump the source content version (v1 -> v2 -> ...)."""
    match = re.fullmatch(r"v(\d+)", current.strip())
    if not match:
        raise IngestionError(f"non-numeric content version: {current}")
    return f"v{int(match.group(1)) + 1}"


def _next_version_for(source_id: str, current: str, accepted_count: int) -> str:
    """Monotonic next version independent of the prior format.

    Fixture sources carry date-style content versions (for example
    ``synthetic-2026-11-28``); ingested versions are always ``vN`` numbers
    derived from the number of ACCEPTED ingestion events already recorded
    for the source, so versions never collide and always increase.
    """
    return f"v{accepted_count + 1}"


@dataclass
class IngestionOutcome:
    source_id: str
    content_version: str
    content_sha256: str
    chunk_count: int
    exact_duplicates: int
    near_duplicates: int
    quarantined: bool
    quarantine_reasons: list[str]
    skipped: bool = False


async def ingest_document(
    *,
    session: AsyncSession,
    source: SourceModel,
    kind: DocumentKind,
    raw: str,
    embedder: EmbeddingProvider,
    operator: str,
    now: datetime | None = None,
    audit: bool = True,
) -> IngestionOutcome:
    """Full ingestion workflow for one document into one approved source.

    Permission enforcement is layered: this function requires an APPROVED
    source row whose approved_uses permit retrieval; the admin route
    additionally requires a platform-admin principal. The workflow:

      1. parse (quarantine on failure),
      2. chunk deterministically,
      3. detect duplicates (against existing + within batch; provenance
         statistics ONLY - they never gate acceptance),
      4. skip identical content (same normalized sha256 and same version),
      5. accept any document whose ordered chunk sequence CHANGED - a
         revised document is a replacement snapshot: near-duplicates
         (small factual changes such as a revised tax rate) are
         re-indexed, NOT discarded; only a byte-identical chunk
         sequence is quarantined as fully duplicated,
      6. replace chunks, bump content version, update refreshed_at,
      7. write the immutable provenance event (+ audit trail).

    Quarantined documents are recorded but never indexed. A document is
    quarantined as fully duplicated ONLY when its ordered chunk sequence
    is byte-identical to the indexed sequence (provenance duplicate
    counts are reported but never discard revised content).
    """
    # Serialize version allocation and index replacement for a source on
    # PostgreSQL. Refresh identity-map state after acquiring the row lock.
    locked_source = (
        await session.execute(
            select(SourceModel)
            .where(SourceModel.source_id == source.source_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one()
    source = locked_source
    if source.status != "approved":
        raise IngestionError(
            f"ingestion refused: source {source.source_id} is not approved "
            f"(status={source.status})"
        )
    if "retrieval" not in (source.approved_uses or []):
        raise IngestionError(
            f"ingestion refused: source {source.source_id} does not permit "
            "retrieval use"
        )

    now = now or datetime.now(UTC)
    reasons: list[str] = []
    chunks: list[str] = []
    quarantined = False
    try:
        report = parse_document(kind, raw)
    except IngestionError as exc:
        quarantined = True
        reasons.append(str(exc))
    else:
        chunks = chunk_document(report.text)

    content_sha256 = _sha256(raw)

    existing_rows = (
        (
            await session.execute(
                select(SourceChunkModel.content)
                .where(SourceChunkModel.source_id == source.source_id)
                .order_by(SourceChunkModel.ordinal, SourceChunkModel.id)
            )
        )
        .scalars()
        .all()
    )
    existing = list(existing_rows)

    # Identical re-submission of the last accepted payload is a no-op. This
    # check runs BEFORE duplicate detection: an identical payload necessarily
    # duplicates every chunk, which would otherwise be recorded as a
    # quarantine instead of the (correct) no-op.
    if (
        not quarantined
        and content_sha256 == source.ingested_sha256
        and existing
    ):
        return IngestionOutcome(
            source_id=source.source_id,
            content_version=source.content_version,
            content_sha256=content_sha256,
            chunk_count=len(existing),
            exact_duplicates=0,
            near_duplicates=0,
            quarantined=False,
            quarantine_reasons=[],
            skipped=True,
        )

    exact: list[int] = []
    near: list[int] = []
    accepted_chunks: list[str] = []
    if not quarantined:
        duplicates = detect_duplicates(chunks, existing)
        exact, near = duplicates.exact_duplicates, duplicates.near_duplicates
        # DIRECTIVE 009 correction: the acceptance gate is a genuine
        # CONTENT CHANGE of the ordered chunk sequence, never chunk-level
        # novelty. A small factual change (for example a revised tax
        # rate) MUST NOT be discarded merely because the surrounding
        # text is highly similar (near-duplicate): the incoming snapshot
        # replaces the index, unchanged passages keep their rows and
        # embeddings, and changed passages (near-duplicates included)
        # are re-indexed. Duplicate detection remains PROVENANCE
        # reporting; only a byte-identical chunk sequence is the legacy
        # all-duplicate quarantine.
        incoming = list(dict.fromkeys(chunks))
        if existing and incoming == existing:
            quarantined = True
            reasons.append(
                "every chunk duplicates existing content for this source"
            )
        else:
            accepted_chunks = incoming

    from lightworld_ai.models import IngestionEventModel  # local import: model ordering

    # Monotonic version numbering: vN where N is derived from the count of
    # ACCEPTED ingestion events already recorded for this source (fixture
    # sources carry date-style versions that cannot be bumped arithmetically).
    accepted_count = len(
        (
            await session.execute(
                select(IngestionEventModel.id).where(
                    IngestionEventModel.source_id == source.source_id,
                    IngestionEventModel.quarantined.is_(False),
                )
            )
        )
        .scalars()
        .all()
    )

    if quarantined:
        session.add(
            IngestionEventModel(
                source_id=source.source_id,
                content_version=source.content_version,
                content_sha256=content_sha256,
                parser_kind=kind,
                chunk_count=0,
                duplicate_chunk_count=0,
                quarantined=True,
                quarantine_reasons=reasons,
                ingested_by=operator,
                created_at=now,
            )
        )
        if audit:
            session.add(
                AuditEventModel(
                    tenant_id=None,
                    actor="knowledge-ingestion",
                    action="knowledge.ingest.quarantined",
                    detail={
                        "source_id": source.source_id,
                        "operator": operator,
                        "reasons": reasons[:10],
                    },
                )
            )
        await session.flush()
        return IngestionOutcome(
            source_id=source.source_id,
            content_version=source.content_version,
            content_sha256=content_sha256,
            chunk_count=0,
            exact_duplicates=len(exact),
            near_duplicates=len(near),
            quarantined=True,
            quarantine_reasons=reasons,
        )

    # Incremental re-index (DIRECTIVE 009 Task 2): unchanged chunks keep
    # their rows AND computed embeddings; only novel chunks are embedded
    # and inserted, only vanished chunks are removed.
    from lightworld_ai.knowledge.engine import apply_incremental_index

    delta = await apply_incremental_index(
        session, source=source, new_chunks=accepted_chunks, embedder=embedder, now=now
    )
    new_version = _next_version_for(source.source_id, source.content_version, accepted_count)
    source.content_version = new_version
    source.refreshed_at = now
    source.ingested_sha256 = content_sha256
    session.add(
        IngestionEventModel(
            source_id=source.source_id,
            content_version=new_version,
            content_sha256=content_sha256,
            parser_kind=kind,
            chunk_count=len(accepted_chunks),
            duplicate_chunk_count=len(exact) + len(near),
            quarantined=False,
            quarantine_reasons=[],
            ingested_by=operator,
            created_at=now,
        )
    )
    if audit:
        session.add(
            AuditEventModel(
                tenant_id=None,
                actor="knowledge-ingestion",
                action="knowledge.ingest.accepted",
                detail={
                    "source_id": source.source_id,
                    "content_version": new_version,
                    "chunk_count": len(accepted_chunks),
                    "exact_duplicates": len(exact),
                    "near_duplicates": len(near),
                    "incremental": {
                        "kept": delta.unchanged,
                        "added": len(delta.added),
                        "removed": delta.removed,
                        "preserved_embeddings": delta.preserved_embeddings,
                    },
                    "operator": operator,
                },
            )
        )
    await session.flush()
    return IngestionOutcome(
        source_id=source.source_id,
        content_version=new_version,
        content_sha256=content_sha256,
        chunk_count=len(accepted_chunks),
        exact_duplicates=len(exact),
        near_duplicates=len(near),
        quarantined=False,
        quarantine_reasons=[],
    )
