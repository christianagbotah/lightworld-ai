"""Advanced knowledge retrieval API (DIRECTIVE 008 Task 3).

Authenticated endpoints exposing the production-shaped retrieval
architecture:

* ``POST /knowledge/retrieve`` - hybrid search + rerank + document-level
  provenance + freshness tiers + cross-source conflict detection.
* ``POST /knowledge/validate-claims`` - claim-level citation validation
  of an answer against retrieved passages.
* ``POST /acquisition/propose`` - validate an acquisition proposal
  against an approved source (fail-closed gates; nothing is fetched;
  platform-admin only, mirroring the ingestion route's posture).

Nothing here can retrieve unpermitted sources: the base hybrid retriever
enforces the canonical permission contract on every query.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from lightworld_ai.api.deps import (
    AuthContext,
    get_current_user,
    get_db,
    require_platform_admin,
)
from lightworld_ai.knowledge.acquisition import (
    AcquisitionError,
    propose_acquisition,
)
from lightworld_ai.knowledge.advanced import (
    retrieve_with_evidence,
    validate_claims,
)
from lightworld_ai.source_policy import Use

router = APIRouter(tags=["knowledge"])


def _retriever_for(request: Request):  # type: ignore[no-untyped-def]
    from lightworld_ai.knowledge.retrieval import HybridRetriever

    retriever = HybridRetriever(
        embedder=request.app.state.embedding_provider, top_k=6
    )
    return retriever


class RetrieveRequest(BaseModel):
    query: str = Field(min_length=1, max_length=400)
    top_k: int | None = Field(default=None, ge=1, le=16)
    rerank: bool = True


class ValidateClaimsRequest(BaseModel):
    answer: str = Field(min_length=1, max_length=8000)
    context: list[int] = Field(default_factory=list)


class AcquisitionProposeRequest(BaseModel):
    source_id: str = Field(min_length=1, max_length=64)
    target_url: str = Field(min_length=1, max_length=2048)
    scope: str = Field(min_length=1, max_length=128)
    justification: str = Field(min_length=1, max_length=2000)


@router.post("/knowledge/retrieve")
async def knowledge_retrieve(
    body: RetrieveRequest,
    request: Request,
    user: AuthContext = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    retriever = _retriever_for(request)
    evidence = await retrieve_with_evidence(
        retriever,
        session,
        body.query,
        top_k=body.top_k,
        rerank_enabled=body.rerank,
    )
    return evidence.to_dict()


@router.post("/knowledge/validate-claims")
async def knowledge_validate_claims(
    body: ValidateClaimsRequest,
    request: Request,
    user: AuthContext = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    """Claim-level citation validation against the CURRENTLY retrieved
    passages for the supplied chunk ids.

    The client supplies the chunk ids that were retrieved for the
    answer (the conversation already carried them as citations); the
    endpoint reloads those passages and validates every claim sentence.
    """
    from sqlalchemy import select

    from lightworld_ai.gateway.base import RetrievedChunk, SourceInfo
    from lightworld_ai.knowledge.retrieval import HybridRetriever
    from lightworld_ai.models import SourceChunkModel, SourceModel

    if not body.context:
        return {"claims": [], "all_supported": True, "note": "no context supplied"}
    stmt = (
        select(SourceChunkModel, SourceModel)
        .join(SourceModel, SourceChunkModel.source_id == SourceModel.source_id)
        .where(
            SourceModel.status == "approved",
            SourceChunkModel.id.in_(body.context),
        )
    )
    rows = (await session.execute(stmt)).all()
    retriever = HybridRetriever(embedder=request.app.state.embedding_provider)
    chunks: list[RetrievedChunk] = []
    for chunk_row, source_row in rows:
        approval = retriever.permission_for(source_row)
        if not approval.permits(Use.RETRIEVAL):
            continue
        chunks.append(
            RetrievedChunk(
                chunk_id=chunk_row.id,
                source_id=source_row.source_id,
                ordinal=chunk_row.ordinal,
                content=chunk_row.content,
                score=1.0,
                source=SourceInfo(
                    source_id=source_row.source_id,
                    title=source_row.title,
                    publisher=source_row.publisher,
                    url=source_row.url,
                    license_reference=source_row.license_reference,
                    synthetic=source_row.synthetic,
                    content_version=source_row.content_version,
                    refreshed_at=(
                        source_row.refreshed_at.isoformat()
                        if source_row.refreshed_at
                        else ""
                    ),
                ),
            )
        )
    claims = validate_claims(body.answer, chunks)
    statuses = [claim.status for claim in claims]
    all_supported = all(s in ("supported-cited", "informational") for s in statuses)
    return {
        "claims": [claim.to_dict() for claim in claims],
        "all_supported": all_supported,
        "context_chunks": len(chunks),
    }


@router.post("/acquisition/propose")
async def acquisition_propose(
    body: AcquisitionProposeRequest,
    admin: AuthContext = Depends(require_platform_admin),
    session: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    try:
        plan = await propose_acquisition(
            session,
            source_id=body.source_id,
            target_url=body.target_url,
            scope=body.scope,
            justification=body.justification,
            requested_by=admin.user_id,
        )
    except AcquisitionError as exc:
        await session.rollback()
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from exc
    await session.commit()
    return {
        "plan": plan.to_dict(),
        "note": (
            "proposal validated and audited; nothing was fetched - "
            "execution requires a separately reviewed fetcher"
        ),
    }
