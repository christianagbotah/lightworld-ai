"""Lumi Research workflow endpoints (DIRECTIVE 007 Task 4).

Tenant-scoped, authenticated. Honesty contract on every surface:

  * discovery via the approved-registry adapter is REAL and deterministic;
  * external web discovery refuses honestly until a verified provider is
    configured - references are never fabricated;
  * credibility is structured operator metadata (validated);
  * citations and report exports are deterministic;
  * evidence comparison and conflicts are computed, not interpreted.
"""
from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from lightworld_ai.api.deps import AuthContext, get_current_user, get_db
from lightworld_ai.models import (
    AuditEventModel,
    ResearchCitationModel,
    ResearchCollectionModel,
    ResearchReportModel,
    ResearchSessionModel,
    ResearchSourceModel,
    SourceModel,
)
from lightworld_ai.research.workflow import (
    ClaimRecord,
    DiscoveredSource,
    DiscoveryUnavailable,
    assemble_report,
    build_discovery_adapters,
    compare_evidence,
    ensure_aware,
    export_report_markdown,
    format_citation,
    validate_credibility,
)

router = APIRouter(prefix="/research", tags=["research-workflow"])

MAX_SESSIONS_PER_TENANT = 100
MAX_SOURCES_PER_SESSION = 200
MAX_CLAIMS = 500


class SessionCreate(BaseModel):
    title: str = Field(min_length=1, max_length=255)
    topic: str = Field(default="", max_length=512)


class SessionPublic(BaseModel):
    session_id: str
    title: str
    topic: str
    status: str
    created_at: str


class CollectionCreate(BaseModel):
    title: str = Field(min_length=1, max_length=255)
    description: str = Field(default="", max_length=512)


class DiscoverRequest(BaseModel):
    query: str = Field(min_length=1, max_length=512)
    limit: int = Field(default=10, ge=1, le=25)


class SourceRecord(BaseModel):
    url: str = Field(default="", max_length=1024)
    title: str = Field(min_length=1, max_length=255)
    publisher: str = Field(default="", max_length=255)
    source_type: str = Field(default="web", max_length=24)
    credibility_tier: str = Field(default="unverified", max_length=16)
    credibility_verified: bool = False
    credibility_notes: str = Field(default="", max_length=512)
    license_reference: str = Field(default="", max_length=255)
    collection_id: str | None = None
    published_at: str | None = None


class CredibilityUpdate(BaseModel):
    credibility_tier: str
    credibility_verified: bool
    credibility_notes: str = Field(default="", max_length=512)


class CitationCreate(BaseModel):
    source_id: str = Field(min_length=1)
    excerpt: str = Field(default="", max_length=4000)


class ClaimInput(BaseModel):
    statement: str = Field(min_length=1, max_length=400)
    source_ref: str = Field(min_length=1, max_length=64)
    value: str = Field(min_length=1, max_length=400)


class EvidenceCompareRequest(BaseModel):
    claims: list[ClaimInput] = Field(min_length=1, max_length=MAX_CLAIMS)


class ReportSection(BaseModel):
    title: str = Field(min_length=1, max_length=255)
    text: str = Field(min_length=1, max_length=20_000)


class ReportCreate(BaseModel):
    title: str = Field(min_length=1, max_length=255)
    sections: list[ReportSection] = Field(min_length=1, max_length=40)


def _public_session(row: ResearchSessionModel) -> SessionPublic:
    return SessionPublic(
        session_id=row.id,
        title=row.title,
        topic=row.topic,
        status=row.status,
        created_at=row.created_at.isoformat() if row.created_at else "",
    )


async def _tenant_session(
    session: AsyncSession, tenant_id: str, session_id: str
) -> ResearchSessionModel:
    row = await session.get(ResearchSessionModel, session_id)
    if row is None or row.tenant_id != tenant_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="session not found")
    return row


@router.post("/sessions", response_model=SessionPublic,
             status_code=status.HTTP_201_CREATED)
async def create_session(
    body: SessionCreate,
    user: AuthContext = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> SessionPublic:
    rows = await session.execute(
        select(ResearchSessionModel.id).where(
            ResearchSessionModel.tenant_id == user.tenant_id
        )
    )
    if len(rows.scalars().all()) >= MAX_SESSIONS_PER_TENANT:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            detail=f"tenant already has the maximum number of sessions ({MAX_SESSIONS_PER_TENANT})",
        )
    row = ResearchSessionModel(
        id=str(uuid4()),
        tenant_id=user.tenant_id,
        owner_id=user.user_id,
        title=body.title,
        topic=body.topic,
    )
    session.add(row)
    session.add(
        AuditEventModel(
            tenant_id=user.tenant_id,
            actor=user.email,
            action="research.session_created",
            detail={"session_id": row.id, "title": body.title},
        )
    )
    await session.commit()
    return _public_session(row)


@router.get("/sessions", response_model=list[SessionPublic])
async def list_sessions(
    user: AuthContext = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> list[SessionPublic]:
    rows = (
        await session.execute(
            select(ResearchSessionModel)
            .where(ResearchSessionModel.tenant_id == user.tenant_id)
            .order_by(ResearchSessionModel.created_at.desc())
        )
    ).scalars()
    return [_public_session(row) for row in rows]


@router.post("/sessions/{session_id}/collections",
             status_code=status.HTTP_201_CREATED)
async def create_collection(
    session_id: str,
    body: CollectionCreate,
    user: AuthContext = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    rs = await _tenant_session(session, user.tenant_id, session_id)
    row = ResearchCollectionModel(
        id=str(uuid4()),
        tenant_id=rs.tenant_id,
        session_id=rs.id,
        title=body.title,
        description=body.description,
    )
    session.add(row)
    await session.commit()
    return {
        "collection_id": row.id,
        "title": row.title,
        "session_id": rs.id,
    }


@router.post("/sessions/{session_id}/discover")
async def discover_sources(
    session_id: str,
    body: DiscoverRequest,
    request: Request,
    user: AuthContext = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    """Run source discovery for the session.

    The approved-registry adapter is REAL (deterministic search over the
    platform's approved sources). External web discovery refuses honestly
    until an operator configures AND verifies a provider.
    """
    rs = await _tenant_session(session, user.tenant_id, session_id)
    approved = (
        await session.execute(
            select(SourceModel).where(SourceModel.status == "approved")
        )
    ).scalars()
    approved_rows = [
        {
            "source_id": s.source_id,
            "title": s.title,
            "publisher": s.publisher,
            "url": s.url,
            "license_reference": s.license_reference,
            "synthetic": bool(s.synthetic),
        }
        for s in approved
    ]
    settings = request.app.state.settings
    adapters = build_discovery_adapters(
        approved_rows=approved_rows,
        web_search_url=getattr(settings, "research_web_search_url", None),
        web_verified=bool(getattr(settings, "research_web_search_verified", False)),
    )
    results: list[DiscoveredSource] = []
    adapter_notes: list[str] = []
    for adapter in adapters:
        try:
            found = await adapter.discover(body.query, body.limit)
            results.extend(found)
        except DiscoveryUnavailable as exc:
            adapter_notes.append(f"{adapter.name}: {exc.reason}")
    return {
        "session_id": rs.id,
        "query": body.query,
        "results": [
            {
                "url": r.url,
                "title": r.title,
                "publisher": r.publisher,
                "source_type": r.source_type,
                "credibility_tier": r.credibility_tier,
                "credibility_verified": r.credibility_verified,
                "license_reference": r.license_reference,
                "adapter": r.adapter,
                "notes": r.notes,
            }
            for r in results
        ],
        "unavailable_adapters": adapter_notes,
        "note": (
            "Discovery searched the platform's approved source registry "
            "only. Recording a source from a result still requires explicit "
            "review; nothing was auto-imported."
        ),
    }


@router.post("/sessions/{session_id}/sources", status_code=status.HTTP_201_CREATED)
async def record_source(
    session_id: str,
    body: SourceRecord,
    user: AuthContext = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    rs = await _tenant_session(session, user.tenant_id, session_id)
    ok, reason = validate_credibility(
        body.credibility_tier, body.credibility_verified, body.credibility_notes
    )
    if not ok:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail=reason)
    count_rows = await session.execute(
        select(ResearchSourceModel.id).where(
            ResearchSourceModel.session_id == rs.id
        )
    )
    if len(count_rows.scalars().all()) >= MAX_SOURCES_PER_SESSION:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            detail=f"session already has the maximum number of sources ({MAX_SOURCES_PER_SESSION})",
        )
    published = None
    if body.published_at:
        try:
            published = datetime.fromisoformat(body.published_at)
        except ValueError as exc:
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST, detail="published_at must be ISO-8601"
            ) from exc
    row = ResearchSourceModel(
        id=str(uuid4()),
        tenant_id=rs.tenant_id,
        session_id=rs.id,
        collection_id=body.collection_id,
        url=body.url,
        title=body.title,
        publisher=body.publisher,
        published_at=published,
        source_type=body.source_type,
        credibility_tier=body.credibility_tier,
        credibility_verified=body.credibility_verified,
        credibility_notes=body.credibility_notes,
        license_reference=body.license_reference,
        discovery_adapter="manual",
    )
    session.add(row)
    await session.commit()
    return {
        "source_id": row.id,
        "title": row.title,
        "credibility_tier": row.credibility_tier,
        "credibility_verified": row.credibility_verified,
    }


@router.get("/sessions/{session_id}/sources")
async def list_sources(
    session_id: str,
    user: AuthContext = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    rs = await _tenant_session(session, user.tenant_id, session_id)
    rows = (
        await session.execute(
            select(ResearchSourceModel)
            .where(ResearchSourceModel.session_id == rs.id)
            .order_by(ResearchSourceModel.retrieved_at.desc())
        )
    ).scalars()
    now = datetime.now(UTC)
    sources = []
    for row in rows:
        freshness = "unknown"
        if row.retrieved_at:
            age = (now - ensure_aware(row.retrieved_at)).days
            freshness = "fresh" if age <= 365 else "stale" if age <= 730 else "archived"
        sources.append(
            {
                "source_id": row.id,
                "title": row.title,
                "publisher": row.publisher,
                "url": row.url,
                "source_type": row.source_type,
                "credibility_tier": row.credibility_tier,
                "credibility_verified": row.credibility_verified,
                "credibility_notes": row.credibility_notes,
                "license_reference": row.license_reference,
                "retrieved_at": row.retrieved_at.isoformat()
                if row.retrieved_at
                else "",
                "freshness": freshness,
            }
        )
    return {"session_id": rs.id, "sources": sources}


@router.patch("/sessions/{session_id}/sources/{source_id}")
async def update_credibility(
    session_id: str,
    source_id: str,
    body: CredibilityUpdate,
    user: AuthContext = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    rs = await _tenant_session(session, user.tenant_id, session_id)
    row = await session.get(ResearchSourceModel, source_id)
    if row is None or row.tenant_id != rs.tenant_id or row.session_id != rs.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="source not found")
    ok, reason = validate_credibility(
        body.credibility_tier, body.credibility_verified, body.credibility_notes
    )
    if not ok:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail=reason)
    row.credibility_tier = body.credibility_tier
    row.credibility_verified = body.credibility_verified
    row.credibility_notes = body.credibility_notes
    await session.commit()
    return {
        "source_id": row.id,
        "credibility_tier": row.credibility_tier,
        "credibility_verified": row.credibility_verified,
    }


@router.post("/sessions/{session_id}/citations",
             status_code=status.HTTP_201_CREATED)
async def create_citation(
    session_id: str,
    body: CitationCreate,
    user: AuthContext = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    rs = await _tenant_session(session, user.tenant_id, session_id)
    source = await session.get(ResearchSourceModel, body.source_id)
    if (
        source is None
        or source.tenant_id != rs.tenant_id
        or source.session_id != rs.id
    ):
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="source not found")
    count_rows = await session.execute(
        select(ResearchCitationModel.id).where(
            ResearchCitationModel.session_id == rs.id
        )
    )
    index = len(count_rows.scalars().all()) + 1
    key = f"[S{index}]"
    formatted = format_citation(
        title=source.title,
        publisher=source.publisher,
        url=source.url,
        published_at=source.published_at,
        retrieved_at=ensure_aware(source.retrieved_at)
        if source.retrieved_at
        else datetime.now(UTC),
        license_reference=source.license_reference,
    )
    row = ResearchCitationModel(
        id=str(uuid4()),
        tenant_id=rs.tenant_id,
        session_id=rs.id,
        source_id=source.id,
        citation_key=key,
        formatted=formatted,
        excerpt=body.excerpt,
    )
    session.add(row)
    await session.commit()
    return {
        "citation_id": row.id,
        "citation_key": row.citation_key,
        "formatted": row.formatted,
        "style": row.style,
    }


@router.get("/sessions/{session_id}/citations")
async def list_citations(
    session_id: str,
    user: AuthContext = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    rs = await _tenant_session(session, user.tenant_id, session_id)
    rows = (
        await session.execute(
            select(ResearchCitationModel)
            .where(ResearchCitationModel.session_id == rs.id)
            .order_by(ResearchCitationModel.created_at)
        )
    ).scalars()
    return {
        "session_id": rs.id,
        "citations": [
            {
                "citation_id": c.id,
                "citation_key": c.citation_key,
                "formatted": c.formatted,
                "excerpt": c.excerpt[:400],
            }
            for c in rows
        ],
    }


@router.post("/sessions/{session_id}/evidence/compare")
async def evidence_compare(
    session_id: str,
    body: EvidenceCompareRequest,
    user: AuthContext = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    """Deterministic evidence comparison with conflict detection."""
    rs = await _tenant_session(session, user.tenant_id, session_id)
    result = compare_evidence(
        [
            ClaimRecord(
                statement_key=claim.statement,
                source_ref=claim.source_ref,
                value=claim.value,
            )
            for claim in body.claims
        ]
    )
    return {"session_id": rs.id, **result}


@router.post("/sessions/{session_id}/reports", status_code=status.HTTP_201_CREATED)
async def create_report(
    session_id: str,
    body: ReportCreate,
    user: AuthContext = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    """Assemble a research report (operator text + deterministic inventory)."""
    rs = await _tenant_session(session, user.tenant_id, session_id)
    source_rows = (
        await session.execute(
            select(ResearchSourceModel).where(
                ResearchSourceModel.session_id == rs.id
            )
        )
    ).scalars()
    citation_rows = (
        await session.execute(
            select(ResearchCitationModel).where(
                ResearchCitationModel.session_id == rs.id
            )
        )
    ).scalars()
    report = assemble_report(
        title=body.title,
        session_title=rs.title,
        sections=[{"title": s.title, "text": s.text} for s in body.sections],
        sources=[
            {
                "title": s.title,
                "publisher": s.publisher,
                "url": s.url,
                "credibility_tier": s.credibility_tier,
                "credibility_verified": s.credibility_verified,
                "license_reference": s.license_reference,
                "retrieved_at": s.retrieved_at,
            }
            for s in source_rows
        ],
        citations=[c.formatted for c in citation_rows],
    )
    row = ResearchReportModel(
        id=str(uuid4()),
        tenant_id=rs.tenant_id,
        session_id=rs.id,
        title=body.title,
        sections=report["sections"],
        evidence_summary=report["evidence_summary"],
    )
    session.add(row)
    session.add(
        AuditEventModel(
            tenant_id=rs.tenant_id,
            actor=user.email,
            action="research.report_created",
            detail={"report_id": row.id, "session_id": rs.id},
        )
    )
    await session.commit()
    return {"report_id": row.id, "report": report}


@router.get("/sessions/{session_id}/reports/{report_id}/export")
async def export_report(
    session_id: str,
    report_id: str,
    format: str = "markdown",
    user: AuthContext = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    """Deterministic report export (markdown or json)."""
    rs = await _tenant_session(session, user.tenant_id, session_id)
    row = await session.get(ResearchReportModel, report_id)
    if row is None or row.tenant_id != rs.tenant_id or row.session_id != rs.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="report not found")
    report = assemble_report(
        title=row.title,
        session_title=rs.title,
        sections=[
            {"title": s.get("title", ""), "text": s.get("text", "")}
            for s in (row.sections or [])
            if isinstance(s, dict)
        ],
        sources=[
            {
                "title": s.get("title", ""),
                "publisher": s.get("publisher", ""),
                "url": s.get("url", ""),
                "credibility_tier": s.get("credibility_tier", "unverified"),
                "credibility_verified": bool(s.get("credibility_verified")),
                "license_reference": s.get("license", ""),
                "retrieved_at": None,
            }
            for s in (row.evidence_summary or {}).get("inventory", [])
            if isinstance(s, dict)
        ],
        citations=[
            str(c)
            for c in (row.evidence_summary or {}).get("citations", [])
        ],
    )
    if format == "markdown":
        return {
            "format": "markdown",
            "content": export_report_markdown(report),
        }
    return {"format": "json", "report": report}
