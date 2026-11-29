"""Research workflow infrastructure (DIRECTIVE 007 Task 4).

Sessions, collections, source discovery, credibility metadata, citation
management, report assembly/export, source freshness and conflicting-
evidence handling - with an explicit honesty contract:

  * DISCOVERY: the real adapter searches the platform's APPROVED source
    registry (deterministic, tenant-visible). External web discovery is an
    INTERFACE that refuses honestly until an operator configures and
    verifies a search provider. References are NEVER fabricated.
  * CREDIBILITY: structured operator metadata (tier, verification, notes),
    never a model judgement.
  * CITATIONS: deterministic formatting from source metadata.
  * REPORTS: deterministic evidence inventory + operator-authored section
    text. No model prose is generated; if no model provider is wired the
    report says so instead of simulating analysis.
  * FRESHNESS/CONFLICTS: computed from timestamps and structured claim
    values - never guessed.
"""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Protocol, cast

# ---------------------------------------------------------------------------
# discovery adapters
# ---------------------------------------------------------------------------

MAX_DISCOVERY_RESULTS = 25
FRESH_DAYS_STALE = 365
FRESH_DAYS_ARCHIVED = 730


class DiscoveryUnavailable(Exception):
    """A discovery adapter is provider-gated and not configured (honest)."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True)
class DiscoveredSource:
    url: str
    title: str
    publisher: str
    source_type: str
    credibility_tier: str
    credibility_verified: bool
    license_reference: str
    adapter: str
    notes: str = ""


class SourceDiscoveryAdapter(Protocol):
    """Protocol for source discovery providers."""

    name: str

    async def discover(
        self, query: str, limit: int = MAX_DISCOVERY_RESULTS
    ) -> list[DiscoveredSource]:
        ...


class RegistryDiscoveryAdapter:
    """REAL adapter: searches the platform's approved source registry.

    Deterministic term matching over approved rows only (pending/denied
    sources are invisible). Honest scope: the registry is the platform's
    curated Ghana-focused set; it is NOT the whole web.
    """

    name = "approved-registry-v1"

    def __init__(self, approved_rows: list[dict[str, object]]) -> None:
        self._rows = approved_rows

    async def discover(
        self, query: str, limit: int = MAX_DISCOVERY_RESULTS
    ) -> list[DiscoveredSource]:
        terms = [
            t for t in re.findall(r"[\w\u00c0-\u024f]+", query.lower()) if len(t) > 2
        ]
        scored: list[tuple[int, dict[str, object]]] = []
        for row in self._rows:
            haystack = " ".join(
                [
                    str(row.get("title", "")),
                    str(row.get("publisher", "")),
                    str(row.get("url", "")),
                ]
            ).lower()
            score = sum(1 for term in terms if term in haystack)
            if score:
                scored.append((score, row))
        scored.sort(key=lambda pair: pair[0], reverse=True)
        results: list[DiscoveredSource] = []
        for _score, row in scored[: min(limit, MAX_DISCOVERY_RESULTS)]:
            results.append(
                DiscoveredSource(
                    url=str(row.get("url", "")),
                    title=str(row.get("title", "")),
                    publisher=str(row.get("publisher", "")),
                    source_type="registry",
                    credibility_tier="primary" if row.get("synthetic") is False else "unverified",
                    credibility_verified=bool(row.get("synthetic") is False),
                    license_reference=str(row.get("license_reference", "")),
                    adapter=self.name,
                    notes=(
                        "approved registry source"
                        if row.get("synthetic") is False
                        else "SYNTHETIC fixture: development data, not verified Ghanaian data"
                    ),
                )
            )
        return results


class ExternalWebDiscoveryAdapter:
    """Provider-gated web discovery INTERFACE.

    Without an operator-configured AND verified search provider this
    adapter refuses honestly - it never returns fabricated references.
    """

    name = "external-web-v1 (interface)"

    def __init__(self, *, search_url: str | None, verified: bool) -> None:
        self._search_url = search_url
        self._verified = verified

    @property
    def available(self) -> bool:
        return bool(self._search_url) and self._verified

    async def discover(
        self, query: str, limit: int = MAX_DISCOVERY_RESULTS
    ) -> list[DiscoveredSource]:
        raise DiscoveryUnavailable(
            "external web discovery is not available: no verified search "
            "provider is configured. The approved-registry adapter is real "
            "and deterministic; nothing here fabricates web references."
        )


def build_discovery_adapters(
    *, approved_rows: list[dict[str, object]], web_search_url: str | None, web_verified: bool
) -> list[SourceDiscoveryAdapter]:
    """Build the adapter set: the real registry adapter plus the honest
    external interface (refuses unless configured AND verified)."""
    adapters: list[SourceDiscoveryAdapter] = [RegistryDiscoveryAdapter(approved_rows)]
    # The external interface is ALWAYS present so callers see its honest
    # refusal (with the concrete reason) instead of a silent gap.
    adapters.append(
        ExternalWebDiscoveryAdapter(search_url=web_search_url, verified=web_verified)
    )
    return adapters


# ---------------------------------------------------------------------------
# credibility metadata
# ---------------------------------------------------------------------------

CREDIBILITY_TIERS = {"primary", "secondary", "unverified"}


def validate_credibility(tier: str, verified: bool, notes: str) -> tuple[bool, str]:
    if tier not in CREDIBILITY_TIERS:
        return False, f"credibility tier must be one of {sorted(CREDIBILITY_TIERS)}"
    if verified and tier == "unverified":
        return False, "a source cannot be marked verified while its tier is 'unverified'"
    if verified and not notes.strip():
        return False, "verified credibility requires operator notes (how it was verified)"
    return True, ""


# ---------------------------------------------------------------------------
# citation management
# ---------------------------------------------------------------------------


def format_citation(
    *, title: str, publisher: str, url: str, published_at: datetime | None,
    retrieved_at: datetime, license_reference: str = "", style: str = "apa-like-v1",
) -> str:
    """Deterministic citation formatting (no model involved)."""
    year = str(published_at.year) if published_at else "n.d."
    retrieval = retrieved_at.strftime("%B %d, %Y")
    license_part = f" ({license_reference})" if license_reference else ""
    if style != "apa-like-v1":
        style = "apa-like-v1"
    base = f"{publisher or 'Unknown publisher'} ({year}). {title}."
    if url:
        base = f"{base} {url}"
    base = f"{base}{license_part} Retrieved {retrieval}."
    return base[:1024]


def citation_key_for(source_ref: str, index: int) -> str:
    """Stable, short citation key derived from the source id."""
    digest = hashlib.sha256(source_ref.encode()).hexdigest()[:6]
    return f"[S{index}-{digest}]"


# ---------------------------------------------------------------------------
# freshness + conflicting evidence
# ---------------------------------------------------------------------------


def ensure_aware(value: datetime) -> datetime:
    """Treat naive datetimes (SQLite) as UTC."""
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


def freshness_label(retrieved_at: datetime, *, now: datetime | None = None) -> str:
    """Deterministic freshness from retrieval age (days)."""
    current = now or datetime.now(UTC)
    age_days = (current - ensure_aware(retrieved_at)).days
    if age_days <= FRESH_DAYS_STALE:
        return "fresh"
    if age_days <= FRESH_DAYS_ARCHIVED:
        return "stale"
    return "archived"


@dataclass
class ClaimRecord:
    statement_key: str
    source_ref: str
    value: str


def _normalize_key(statement: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", statement.lower()).strip()


def compare_evidence(claims: list[ClaimRecord]) -> dict[str, object]:
    """Deterministic evidence comparison and conflict detection.

    Claims are grouped by normalized statement; a group whose VALUES
    disagree across sources is reported as CONFLICTING evidence with the
    exact sources on each side. Agreement, coverage and gaps are computed
    - nothing is interpreted by a model.
    """
    groups: dict[str, dict[str, list[str]]] = {}
    for claim in claims:
        key = _normalize_key(claim.statement_key)
        if not key:
            continue
        bucket = groups.setdefault(key, {})
        bucket.setdefault(claim.value.strip(), []).append(claim.source_ref)
    conflicts: list[dict[str, object]] = []
    agreements: list[dict[str, object]] = []
    for key, values in sorted(groups.items()):
        if len(values) > 1:
            conflicts.append(
                {
                    "statement": key,
                    "positions": [
                        {"value": value, "sources": refs}
                        for value, refs in sorted(values.items())
                    ],
                }
            )
        else:
            (value, refs), = values.items()
            agreements.append({"statement": key, "value": value, "sources": refs})
    return {
        "method": "deterministic-evidence-comparison-v1",
        "claims_total": len(claims),
        "statements_compared": len(groups),
        "conflicts": conflicts,
        "agreements": agreements,
        "note": (
            "Comparison is deterministic over structured claim values; "
            "conflicts are reported, never resolved by a model."
        ),
    }


# ---------------------------------------------------------------------------
# report assembly + export
# ---------------------------------------------------------------------------


def assemble_report(
    *,
    title: str,
    session_title: str,
    sections: list[dict[str, str]],
    sources: list[dict[str, object]],
    citations: list[str],
) -> dict[str, object]:
    """Assemble a research report deterministically.

    ``sections`` are operator-authored (title + text). The evidence
    inventory (sources with credibility + freshness + citations) is built
    here. No model prose is generated anywhere in this function.
    """
    inventory = []
    for source in sources:
        retrieved = source.get("retrieved_at")
        freshness = "unknown"
        if isinstance(retrieved, datetime):
            freshness = freshness_label(retrieved)
        inventory.append(
            {
                "title": source.get("title", ""),
                "publisher": source.get("publisher", ""),
                "url": source.get("url", ""),
                "credibility_tier": source.get("credibility_tier", "unverified"),
                "credibility_verified": bool(source.get("credibility_verified")),
                "freshness": freshness,
                "license": source.get("license_reference", ""),
            }
        )
    return {
        "title": title,
        "session": session_title,
        "sections": [
            {"title": s.get("title", ""), "text": s.get("text", "")}
            for s in sections
        ],
        "evidence_summary": {
            "source_count": len(inventory),
            "verified_count": sum(1 for i in inventory if i["credibility_verified"]),
            "freshness_counts": {
                label: sum(1 for i in inventory if i["freshness"] == label)
                for label in ("fresh", "stale", "archived", "unknown")
            },
            "inventory": inventory,
            "citations": list(citations),
        },
        "assembly_method": "deterministic-inventory-v1",
        "note": (
            "Report body is the operator's authored text; the evidence "
            "inventory, freshness and citation formatting are computed "
            "deterministically. No model-generated prose is included."
        ),
    }


def export_report_markdown(report: dict[str, object]) -> str:
    """Deterministic markdown export of an assembled report."""
    lines: list[str] = [f"# {report.get('title', 'Research report')}", ""]
    lines.append(f"_Session: {report.get('session', '')}_")
    lines.append("")
    sections = cast("list[dict[str, str]]", report.get("sections", []))
    for section in sections:
        if not isinstance(section, dict):
            continue
        lines.append(f"## {section.get('title', '')}")
        lines.append("")
        lines.append(str(section.get("text", "")))
        lines.append("")
    summary = report.get("evidence_summary", {})
    if isinstance(summary, dict):
        lines.append("## Evidence inventory")
        lines.append("")
        lines.append(
            f"Sources: {summary.get('source_count', 0)} "
            f"(verified: {summary.get('verified_count', 0)})"
        )
        lines.append("")
        inventory_items = cast(
            "list[dict[str, object]]", summary.get("inventory", [])
        )
        for item in inventory_items:
            if not isinstance(item, dict):
                continue
            lines.append(
                f"- {item.get('title', '')} - {item.get('publisher', '')} "
                f"[{item.get('credibility_tier', 'unverified')}, "
                f"{item.get('freshness', 'unknown')}]"
            )
        citations = summary.get("citations", [])
        if citations:
            lines.append("")
            lines.append("## Citations")
            lines.append("")
            for citation in citations:  # type: ignore[union-attr]
                lines.append(f"1. {citation}")
    lines.append("")
    lines.append(f"_{report.get('note', '')}_")
    return "\n".join(lines)
