"""Admin endpoints.

Two strictly separated surfaces (P0-A corrections):

  * GLOBAL (platform admin only): knowledge-source approval workflow and the
    global audit trail. Tenant owners and ordinary users can never reach them.
  * TENANT-SCOPED (tenant admin of that tenant only): the tenant's user
    roster and the tenant's own audit records. Every query filters on the
    authenticated principal's tenant_id; cross-tenant access is impossible.

Reviewer identity is ALWAYS derived from the authenticated principal; request
bodies can never supply it.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from lightworld_ai.api.deps import AuthContext, get_db, require_platform_admin, require_tenant_admin
from lightworld_ai.api.schemas import (
    AcquisitionDuePublic,
    AcquisitionOutcomePublic,
    AcquisitionRefreshRunResponse,
    ContentReviewPublic,
    ContentReviewRequest,
    IngestDocumentRequest,
    IngestDocumentResponse,
    IngestionEventPublic,
    PlatformAdminProvisionRequest,
    SourceDecisionRequest,
    SourcePublic,
    SourceRegisterRequest,
    SourceReviewRequest,
    TrainingDatasetExportRequest,
    UserPublic,
)
from lightworld_ai.knowledge.acquisition_worker import AcquisitionWorkerError
from lightworld_ai.knowledge.ingestion import (
    IngestionError,
    freshness_label,
    ingest_document,
)
from lightworld_ai.knowledge.registry import decide_source, register_source, seed_synthetic_fixtures
from lightworld_ai.models import AuditEventModel, IngestionEventModel, SourceModel, UserModel

router = APIRouter(prefix="/admin", tags=["admin"])


def _public(row: SourceModel) -> SourcePublic:
    return SourcePublic(
        source_id=row.source_id,
        title=row.title,
        publisher=row.publisher,
        url=row.url,
        license_reference=row.license_reference,
        approved_uses=list(row.approved_uses or []),
        synthetic=row.synthetic,
        status=row.status,
        reviewer=row.reviewer,
        content_version=row.content_version,
        refreshed_at=row.refreshed_at.isoformat() if row.refreshed_at else "",
        sector=row.sector or "general",
        commercial_use_permitted=bool(row.commercial_use_permitted),
        freshness=freshness_label(row.refreshed_at),
    )


# ---------------------------------------------------------------------------
# GLOBAL surface: platform administrators only.
# ---------------------------------------------------------------------------


@router.get("/sources", response_model=list[SourcePublic])
async def admin_list_sources(
    _admin: AuthContext = Depends(require_platform_admin),
    session: AsyncSession = Depends(get_db),
) -> list[SourcePublic]:
    rows = (
        await session.execute(select(SourceModel).order_by(SourceModel.source_id))
    ).scalars()
    return [_public(row) for row in rows]


@router.post(
    "/sources", response_model=SourcePublic, status_code=status.HTTP_201_CREATED
)
async def admin_register_source(
    body: SourceRegisterRequest,
    admin: AuthContext = Depends(require_platform_admin),
    session: AsyncSession = Depends(get_db),
) -> SourcePublic:
    """P1-002: register a candidate source; approval is a separate decision."""
    try:
        model = await register_source(
            session,
            source_id=body.source_id,
            title=body.title,
            publisher=body.publisher,
            url=body.url,
            license_reference=body.license_reference,
            proposed_uses=body.proposed_uses,
            actor=admin.email,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return _public(model)


@router.post("/sources/{source_id}/decision", response_model=SourcePublic)
async def admin_decide_source(
    source_id: str,
    body: SourceDecisionRequest,
    admin: AuthContext = Depends(require_platform_admin),
    session: AsyncSession = Depends(get_db),
) -> SourcePublic:
    """P1-002: approve/deny with the fail-closed permission contract applied.

    The reviewer identity recorded on the decision is the AUTHENTICATED
    principal (admin.email); the request body cannot supply or override it.
    """
    try:
        model = await decide_source(
            session,
            source_id,
            decision=body.decision,
            reviewer=admin.email,
            approved_uses=body.approved_uses,
            actor=admin.email,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return _public(model)


@router.post("/sources/{source_id}/review", response_model=SourcePublic)
async def admin_review_source(
    source_id: str,
    body: SourceReviewRequest,
    admin: AuthContext = Depends(require_platform_admin),
    session: AsyncSession = Depends(get_db),
) -> SourcePublic:
    """DIRECTIVE 009 Task 2: the licensing + commercial-use review.

    Records the Ghana sector classification, permitted uses and the
    explicit commercial-use determination (fail-closed: commercial use
    is never inferred from public accessibility; training permission
    additionally requires the commercial-use determination).
    """
    from lightworld_ai.knowledge.engine import (
        KnowledgeEngineError,
        review_source,
    )

    source = await session.get(SourceModel, source_id)
    if source is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="source not found")
    try:
        await review_source(
            session,
            source=source,
            reviewer=admin.email,
            approved_uses=body.approved_uses,
            license_reference=body.license_reference,
            sector=body.sector,
            commercial_use_permitted=body.commercial_use_permitted,
            commercial_use_rationale=body.commercial_use_rationale,
            decision="approved" if body.decision == "approve" else "denied",
        )
    except KnowledgeEngineError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return _public(source)


@router.post(
    "/sources/{source_id}/content-review",
    response_model=ContentReviewPublic,
    status_code=status.HTTP_201_CREATED,
)
async def admin_review_content(
    source_id: str,
    body: ContentReviewRequest,
    admin: AuthContext = Depends(require_platform_admin),
    session: AsyncSession = Depends(get_db),
) -> ContentReviewPublic:
    """DIRECTIVE 009 Task 2: human review of an ingested content version.

    Real (non-synthetic) content serves retrieval ONLY for content
    versions carrying an APPROVED review.
    """
    from lightworld_ai.knowledge.engine import (
        KnowledgeEngineError,
        review_content_version,
    )

    source = await session.get(SourceModel, source_id)
    if source is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="source not found")
    version = body.content_version or source.content_version
    try:
        record = await review_content_version(
            session,
            source=source,
            content_version=version,
            reviewer=admin.email,
            decision=body.decision,
            notes=body.notes,
        )
    except KnowledgeEngineError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return ContentReviewPublic(
        id=record.id,
        source_id=record.source_id,
        content_version=record.content_version,
        content_sha256=record.content_sha256 or "",
        decision=record.decision,
        reviewer=record.reviewer,
        notes=record.notes or "",
        created_at=record.created_at.isoformat() if record.created_at else "",
    )


@router.get(
    "/sources/{source_id}/content-reviews",
    response_model=list[ContentReviewPublic],
)
async def admin_list_content_reviews(
    source_id: str,
    _admin: AuthContext = Depends(require_platform_admin),
    session: AsyncSession = Depends(get_db),
) -> list[ContentReviewPublic]:
    """Human review history for a source's content versions."""
    from sqlalchemy import select as _select

    from lightworld_ai.models import KnowledgeContentReviewModel

    rows = (
        (
            await session.execute(
                _select(KnowledgeContentReviewModel)
                .where(KnowledgeContentReviewModel.source_id == source_id)
                .order_by(KnowledgeContentReviewModel.id.desc())
            )
        )
        .scalars()
        .all()
    )
    return [
        ContentReviewPublic(
            id=row.id,
            source_id=row.source_id,
            content_version=row.content_version,
            content_sha256=row.content_sha256 or "",
            decision=row.decision,
            reviewer=row.reviewer,
            notes=row.notes or "",
            created_at=row.created_at.isoformat() if row.created_at else "",
        )
        for row in rows
    ]


@router.post("/knowledge/export-training-dataset")
async def admin_export_training_dataset(
    body: TrainingDatasetExportRequest,
    admin: AuthContext = Depends(require_platform_admin),
    session: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    """DIRECTIVE 009 Task 2: authorized training-dataset export.

    Every gate is enforced fail-closed (approved source, explicit
    TRAINING permission, commercial-use determination, human-approved
    content version). The export registers a content-hashed dataset
    with the split assignment bound through the training-integrity
    module; nothing is exported from publicly-accessible-but-unlicensed
    content.
    """
    from lightworld_ai.knowledge.engine import (
        KnowledgeEngineError,
        export_training_dataset,
    )

    source = await session.get(SourceModel, body.source_id)
    if source is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="source not found")
    try:
        export = await export_training_dataset(
            session,
            source=source,
            dataset_id=body.dataset_id,
            actor=admin.email,
        )
    except KnowledgeEngineError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return {
        "dataset_id": export.dataset_id,
        "artifact_sha256": export.artifact_sha256,
        "dataset_splits_sha256": export.splits_sha256,
        "item_count": export.item_count,
        "splits": export.splits,
    }


@router.post("/fixtures/seed", response_model=list[str])
async def admin_seed_fixtures(
    _admin: AuthContext = Depends(require_platform_admin),
    session: AsyncSession = Depends(get_db),
) -> list[str]:
    """Seed the clearly-labelled synthetic fixtures (idempotent)."""
    return await seed_synthetic_fixtures(session)


@router.post("/ingest", response_model=IngestDocumentResponse)
async def admin_ingest_document(
    body: IngestDocumentRequest,
    request: Request,
    admin: AuthContext = Depends(require_platform_admin),
    session: AsyncSession = Depends(get_db),
) -> IngestDocumentResponse:
    """DIRECTIVE 005 Task 3: ingest one document into an APPROVED source.

    Platform-admin only; the operator identity recorded in the provenance
    event is the authenticated principal, never the request body. Unparseable
    or fully duplicated documents are QUARANTINED with reasons (never
    indexed); accepted documents bump the source content version, replace
    its chunks (deterministic chunking + embeddings from the provider-
    independent embedder) and update freshness.
    """
    source = await session.get(SourceModel, body.source_id)
    if source is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="source not found"
        )
    try:
        outcome = await ingest_document(
            session=session,
            source=source,
            kind=body.kind,  # type: ignore[arg-type]
            raw=body.content,
            embedder=request.app.state.embedding_provider,
            operator=admin.email,
        )
    except IngestionError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    await session.commit()
    return IngestDocumentResponse(
        source_id=outcome.source_id,
        content_version=outcome.content_version,
        content_sha256=outcome.content_sha256,
        chunk_count=outcome.chunk_count,
        exact_duplicates=outcome.exact_duplicates,
        near_duplicates=outcome.near_duplicates,
        quarantined=outcome.quarantined,
        quarantine_reasons=outcome.quarantine_reasons,
        skipped=outcome.skipped,
        freshness=freshness_label(source.refreshed_at),
    )


@router.post(
    "/acquisition/refresh",
    response_model=AcquisitionRefreshRunResponse,
)
async def admin_acquisition_refresh_run(
    request: Request,
    admin: AuthContext = Depends(require_platform_admin),
    session: AsyncSession = Depends(get_db),
) -> AcquisitionRefreshRunResponse:
    """DIRECTIVE 009 Task 2 completion: run one acquisition-worker beat.

    Schedules refresh tasks for every approved, retrieval-permitted
    source whose freshness label is ``stale`` or ``never refreshed``
    (optionally ``aging`` via ``?include_aging=true``), then executes
    ONE deterministic beat of the reviewed acquisition pipeline
    (gates -> safe fetch -> hash -> parse -> ingest -> verify). The
    worker NEVER auto-approves content: real sources still await the
    hash-bound human review before serving. Fetching uses the
    deployment's wired fetcher - the DEFAULT fetcher refuses (no
    external fetching capability is active), reported honestly.
    """
    from lightworld_ai.knowledge.acquisition_worker import AcquisitionWorker

    include_aging = request.query_params.get("include_aging", "").lower() in (
        "1",
        "true",
        "yes",
    )
    fetcher = getattr(request.app.state, "acquisition_fetcher", None)
    worker = AcquisitionWorker(fetcher=fetcher)
    try:
        tasks = await worker.enqueue_due_refreshes(
            session, include_aging=include_aging
        )
        outcomes = await worker.run_once(session)
    except AcquisitionWorkerError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    await session.commit()
    return AcquisitionRefreshRunResponse(
        scheduled=len(tasks),
        outcomes=[
            AcquisitionOutcomePublic(
                source_id=outcome.source_id,
                target_url=outcome.target_url,
                status=outcome.status,
                detail=outcome.detail,
                attempts_used=outcome.attempts_used,
                fetched_sha256=outcome.fetched_sha256,
                chunk_count=outcome.chunk_count,
                content_version=outcome.content_version,
                verification_ok=bool(
                    outcome.verification and outcome.verification.ok
                ),
                verification_checks=dict(
                    outcome.verification.checks if outcome.verification else {}
                ),
                serving_allowed=bool(
                    outcome.verification and outcome.verification.serving_allowed
                ),
                pending_human_review=bool(
                    outcome.verification and outcome.verification.pending_human_review
                ),
            )
            for outcome in outcomes
        ],
    )


@router.get(
    "/acquisition/due",
    response_model=list[AcquisitionDuePublic],
)
async def admin_acquisition_due_refreshes(
    admin: AuthContext = Depends(require_platform_admin),
    session: AsyncSession = Depends(get_db),
) -> list[AcquisitionDuePublic]:
    """Freshness monitoring: sources currently due for a refresh."""
    from lightworld_ai.knowledge.acquisition_worker import AcquisitionWorker

    worker = AcquisitionWorker()
    due = await worker.due_refreshes(session)
    return [
        AcquisitionDuePublic(
            source_id=source.source_id,
            title=source.title,
            url=source.url,
            sector=source.sector or "general",
            freshness=label,
        )
        for source, label in due
    ]


@router.get("/ingestion/events", response_model=list[IngestionEventPublic])
async def admin_ingestion_events(
    source_id: str | None = None,
    limit: int = 50,
    _admin: AuthContext = Depends(require_platform_admin),
    session: AsyncSession = Depends(get_db),
) -> list[IngestionEventPublic]:
    """DIRECTIVE 005 Task 3: immutable ingestion provenance log."""
    bounded = max(1, min(limit, 200))
    stmt = select(IngestionEventModel).order_by(
        IngestionEventModel.created_at.desc(), IngestionEventModel.id.desc()
    )
    if source_id is not None:
        stmt = stmt.where(IngestionEventModel.source_id == source_id)
    rows = (await session.execute(stmt.limit(bounded))).scalars()
    return [
        IngestionEventPublic(
            event_id=row.id,
            source_id=row.source_id,
            content_version=row.content_version,
            content_sha256=row.content_sha256,
            parser_kind=row.parser_kind,
            chunk_count=row.chunk_count,
            duplicate_chunk_count=row.duplicate_chunk_count,
            quarantined=row.quarantined,
            quarantine_reasons=list(row.quarantine_reasons or []),
            ingested_by=row.ingested_by,
            created_at=row.created_at.isoformat(),
        )
        for row in rows
    ]


@router.get("/audit")
async def admin_audit(
    _admin: AuthContext = Depends(require_platform_admin),
    session: AsyncSession = Depends(get_db),
) -> list[dict[str, object]]:
    """Global audit trail: platform personnel only."""
    rows = (
        await session.execute(
            select(AuditEventModel).order_by(AuditEventModel.id.desc()).limit(200)
        )
    ).scalars()
    return [
        {
            "id": row.id,
            "tenant_id": row.tenant_id,
            "actor": row.actor,
            "action": row.action,
            "detail": row.detail,
            "created_at": row.created_at.isoformat(),
        }
        for row in rows
    ]


# ---------------------------------------------------------------------------
# PLATFORM ADMIN PROVISIONING (explicit, audited; P0-A correction).
# ---------------------------------------------------------------------------


@router.post("/platform/provision", response_model=UserPublic)
async def provision_platform_admin(
    body: PlatformAdminProvisionRequest,
    admin: AuthContext = Depends(require_platform_admin),
    session: AsyncSession = Depends(get_db),
) -> UserPublic:
    """Grant or revoke platform-admin authority for a user.

    This is the ONLY request path that can change platform_admin status, and
    it requires an already-authenticated platform administrator. The very
    first platform admin is bootstrapped out-of-band through
    scripts/provision_platform_admin.py (direct database access by Lightworld
    personnel). Every change is audit-logged with grantor and grantee.
    """
    result = await session.execute(select(UserModel).where(UserModel.email == body.email))
    user = result.scalar_one_or_none()
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="unknown user for provisioning"
        )
    previous_role = user.role
    action = "platform_admin.granted" if body.grant else "platform_admin.revoked"
    user.role = "platform_admin" if body.grant else "member"
    session.add(user)
    session.add(
        AuditEventModel(
            tenant_id=user.tenant_id,
            actor=admin.email,
            action=action,
            detail={
                "target_user": user.email,
                "target_user_id": user.id,
                "previous_role": previous_role,
                "new_role": user.role,
                "granted_by": admin.email,
            },
        )
    )
    await session.flush()
    return UserPublic(
        user_id=user.id,
        tenant_id=user.tenant_id,
        email=user.email,
        display_name=user.display_name,
        role=user.role,
    )


# ---------------------------------------------------------------------------
# TENANT-SCOPED surface: tenant administrators of that tenant only.
# Every query is filtered on the principal's own tenant_id.
# ---------------------------------------------------------------------------


@router.get("/tenant/users", response_model=list[UserPublic])
async def tenant_list_users(
    admin: AuthContext = Depends(require_tenant_admin),
    session: AsyncSession = Depends(get_db),
) -> list[UserPublic]:
    """List the users of the caller's OWN tenant (never other tenants)."""
    rows = (
        await session.execute(
            select(UserModel)
            .where(UserModel.tenant_id == admin.tenant_id)
            .order_by(UserModel.created_at, UserModel.email)
        )
    ).scalars()
    return [
        UserPublic(
            user_id=row.id,
            tenant_id=row.tenant_id,
            email=row.email,
            display_name=row.display_name,
            role=row.role,
        )
        for row in rows
    ]


@router.get("/tenant/audit")
async def tenant_audit(
    admin: AuthContext = Depends(require_tenant_admin),
    session: AsyncSession = Depends(get_db),
) -> list[dict[str, object]]:
    """Audit records for the caller's OWN tenant only."""
    rows = (
        await session.execute(
            select(AuditEventModel)
            .where(AuditEventModel.tenant_id == admin.tenant_id)
            .order_by(AuditEventModel.id.desc())
            .limit(200)
        )
    ).scalars()
    return [
        {
            "id": row.id,
            "tenant_id": row.tenant_id,
            "actor": row.actor,
            "action": row.action,
            "detail": row.detail,
            "created_at": row.created_at.isoformat(),
        }
        for row in rows
    ]


@router.get("/metrics")
async def admin_metrics(
    _admin: AuthContext = Depends(require_platform_admin),
    session: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    """DIRECTIVE 005 Task 5: administrative dashboard metrics.

    Platform-admin only, aggregate counts computed from the live database:
    tenants, users, sessions, messages, sources (by status), subscriptions
    (by plan/status), ingestion events (accepted/quarantined) and usage
    events (last 24h). No per-user or cross-tenant record details - only
    global aggregates.
    """
    from datetime import UTC, datetime, timedelta

    from sqlalchemy import func, select

    from lightworld_ai.models import (
        ChatSessionModel,
        IngestionEventModel,
        MessageModel,
        SourceModel,
        SubscriptionModel,
        TenantModel,
        UsageEventModel,
    )

    async def _count(stmt) -> int:  # type: ignore[no-untyped-def]
        return int((await session.execute(stmt)).scalar_one())

    users_total = await _count(select(func.count()).select_from(UserModel))
    tenants_total = await _count(select(func.count()).select_from(TenantModel))
    sessions_total = await _count(select(func.count()).select_from(ChatSessionModel))
    messages_total = await _count(select(func.count()).select_from(MessageModel))

    sources_by_status: dict[str, int] = dict(
        (await session.execute(
            select(SourceModel.status, func.count())
            .group_by(SourceModel.status)
        )).all()
    )
    subscriptions_by_plan: dict[str, int] = dict(
        (await session.execute(
            select(SubscriptionModel.plan, func.count())
            .where(SubscriptionModel.status == "active")
            .group_by(SubscriptionModel.plan)
        )).all()
    )
    ingestion_accepted = await _count(
        select(func.count()).select_from(IngestionEventModel).where(
            IngestionEventModel.quarantined.is_(False)
        )
    )
    ingestion_quarantined = await _count(
        select(func.count()).select_from(IngestionEventModel).where(
            IngestionEventModel.quarantined.is_(True)
        )
    )
    since = datetime.now(UTC) - timedelta(hours=24)
    usage_24h = await _count(
        select(func.count()).select_from(UsageEventModel).where(
            UsageEventModel.created_at >= since
        )
    )

    return {
        "users": users_total,
        "tenants": tenants_total,
        "sessions": sessions_total,
        "messages": messages_total,
        "sources_by_status": sources_by_status,
        "active_subscriptions_by_plan": subscriptions_by_plan,
        "ingestion_events": {
            "accepted": ingestion_accepted,
            "quarantined": ingestion_quarantined,
        },
        "usage_events_last_24h": usage_24h,
    }


@router.get("/billing/summary")
async def admin_billing_summary(
    _admin: AuthContext = Depends(require_platform_admin),
    session: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    """DIRECTIVE 006 Task 1: administrative billing dashboard.

    Platform-admin only, aggregate-only: payment transaction counts by
    lifecycle status, settled and refunded GHS totals, and active
    entitlements by plan. Sandbox-labelled amounts are always flagged as
    simulated; production settlement stays disabled until the Hubtel
    integration contract is verified and credentials are authorized.
    """
    from lightworld_ai.billing.service import billing_summary

    return await billing_summary(session)


@router.get("/billing/transactions")
async def admin_billing_transactions(
    _admin: AuthContext = Depends(require_platform_admin),
    session: AsyncSession = Depends(get_db),
) -> list[dict[str, object]]:
    """DIRECTIVE 006 Task 1: the global payment transaction ledger.

    Platform-admin only. Exposes every transaction's lifecycle state and
    status history so reconciliation can be inspected without database
    access; amounts carry no customer-identifying data beyond tenant id.
    """
    from lightworld_ai.models import PaymentTransactionModel

    rows = (
        await session.execute(
            select(PaymentTransactionModel)
            .order_by(PaymentTransactionModel.created_at.desc())
            .limit(500)
        )
    ).scalars()
    ledger: list[dict[str, object]] = []
    for row in rows:
        ledger.append(
            {
                "transaction_id": row.id,
                "tenant_id": row.tenant_id,
                "reference": row.reference,
                "plan_code": row.plan_code,
                "provider": row.provider,
                "amount_ghs": float(row.amount_ghs),
                "currency": row.currency,
                "status": row.status,
                "settlement_verified": bool(row.settlement_verified),
                "settlement_channel": row.settlement_channel or None,
                "sandbox": row.provider in ("offline-sandbox", "hubtel-sandbox"),
                "status_history": list(row.status_history or []),
                "created_at": row.created_at.isoformat() if row.created_at else None,
                "settled_at": row.settled_at.isoformat() if row.settled_at else None,
            }
        )
    return ledger


# ---------------------------------------------------------------------------
# DIRECTIVE 007 Task 2: orphaned document blob reconciliation.
# ---------------------------------------------------------------------------


@router.post("/documents/reconcile")
async def admin_reconcile_documents(
    request: Request,
    admin: AuthContext = Depends(require_platform_admin),
    session: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    """Reconcile the document blob store against document records.

    Platform-admin maintenance operation. Deletes ONLY blobs referenced by
    no record of any status; reports referenced digests whose file is
    missing; never touches records. Every deletion is audited per tenant.
    """
    from pathlib import Path

    from lightworld_ai.documents.reconciliation import reconcile_document_storage

    storage_root = Path(
        str(getattr(request.app.state.settings, "documents_storage_root", "./data/documents"))
    )
    report = await reconcile_document_storage(
        session, storage_root=storage_root, actor_email=admin.email
    )
    summary = report.to_dict()
    session.add(
        AuditEventModel(
            tenant_id=None,
            actor=admin.email,
            action="admin.documents.reconciled",
            detail={
                "tenants_scanned": report.tenants_scanned,
                "scanned_blobs": report.scanned_blobs,
                "referenced_blobs": report.referenced_blobs,
                "orphans_deleted": report.orphans_deleted,
                "orphan_bytes_reclaimed": report.orphan_bytes_reclaimed,
                "orphans_failed_count": len(report.orphans_failed),
                "missing_blobs_count": len(report.missing_blobs),
                "skipped_paths_count": len(report.skipped_paths),
            },
        )
    )
    await session.commit()
    return summary


# ----------------------------------------------------------------------
# DIRECTIVE 009 Task 6: Hubtel production contract verification.
# ----------------------------------------------------------------------
class HubtelReadinessRequest(BaseModel):
    """Record one commercial-readiness review (platform admin only).

    Approval requires every checklist item to be explicitly True; an
    approved request with gaps is converted to a refusal naming them.
    """

    contract_reference: str = Field(min_length=3, max_length=255)
    decision: str = Field(pattern="^(approved|refused)$")
    merchant_account_verified: bool = False
    settlement_account_verified: bool = False
    webhook_secret_configured: bool = False
    webhook_signature_verified: bool = False
    rates_and_fees_reviewed: bool = False
    support_and_dispute_contacts_confirmed: bool = False
    data_processing_terms_reviewed: bool = False
    notes: str = Field(default="", max_length=1024)


@router.post("/billing/hubtel/readiness", status_code=status.HTTP_201_CREATED)
async def admin_record_hubtel_readiness(
    body: HubtelReadinessRequest,
    admin: AuthContext = Depends(require_platform_admin),
    session: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    """Record the Hubtel contract-verification review decision.

    The reviewer identity is the authenticated platform-admin principal,
    never the request body. Production paid checkouts stay closed until
    the LATEST decision is an approval.
    """
    from lightworld_ai.billing.compliance import (
        ComplianceError,
        HubtelReadinessInput,
        readiness_state,
        record_hubtel_readiness,
    )

    try:
        payload = HubtelReadinessInput(
            contract_reference=body.contract_reference,
            decision=body.decision,
            merchant_account_verified=body.merchant_account_verified,
            settlement_account_verified=body.settlement_account_verified,
            webhook_secret_configured=body.webhook_secret_configured,
            webhook_signature_verified=body.webhook_signature_verified,
            rates_and_fees_reviewed=body.rates_and_fees_reviewed,
            support_and_dispute_contacts_confirmed=(
                body.support_and_dispute_contacts_confirmed
            ),
            data_processing_terms_reviewed=body.data_processing_terms_reviewed,
            notes=body.notes,
        )
        record = await record_hubtel_readiness(
            session, reviewed_by=admin.email, payload=payload
        )
    except ComplianceError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    await session.commit()
    state = await readiness_state(session)
    return {
        "id": record.id,
        "decision": record.decision,
        "contract_reference": record.contract_reference,
        "reviewed_by": record.reviewed_by,
        "notes": record.notes,
        "production_payments_allowed": state["production_payments_allowed"],
    }


@router.get("/billing/hubtel/readiness")
async def admin_get_hubtel_readiness(
    _admin: AuthContext = Depends(require_platform_admin),
    session: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    """The current commercial-readiness gate state (administrative)."""
    from lightworld_ai.billing.compliance import readiness_state

    return await readiness_state(session)
