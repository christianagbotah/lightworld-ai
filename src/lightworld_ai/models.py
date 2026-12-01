"""SQLAlchemy ORM models. Tenant isolation: every user-scoped table carries tenant_id."""
from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


def utcnow() -> datetime:
    return datetime.now(UTC)


class Base(DeclarativeBase):
    pass


class TenantModel(Base):
    __tablename__ = "tenants"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    name: Mapped[str] = mapped_column(String(255))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class UserModel(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("tenants.id"), index=True
    )
    email: Mapped[str] = mapped_column(String(320), unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(512))
    display_name: Mapped[str] = mapped_column(String(255))
    role: Mapped[str] = mapped_column(String(32), default="member")
    # DIRECTIVE 006 Task 1: credential-change tracking for SESSION
    # REVOCATION. ``credentials_epoch`` increments on every password change
    # (direct or through recovery); every access token embeds the epoch it
    # was issued with and the auth dependency rejects any token carrying a
    # stale epoch - deterministic revocation at any clock precision.
    credentials_updated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    credentials_epoch: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ChatSessionModel(Base):
    __tablename__ = "chat_sessions"
    __table_args__ = (Index("ix_sessions_tenant_user", "tenant_id", "user_id"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(36), ForeignKey("tenants.id"))
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"))
    title: Mapped[str] = mapped_column(String(255), default="New conversation")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )


class RateLimitHitModel(Base):
    """One admitted request inside a distributed sliding window.

    The durable window shared by every API process/replica (DIRECTIVE
    008 Task 7): the per-process limiter was a documented placeholder;
    the count now lives in the database so N replicas enforce ONE limit.
    """

    __tablename__ = "rate_limit_hits"

    id: Mapped[int] = mapped_column(
        BigInteger().with_variant(Integer(), "sqlite"), primary_key=True
    )
    bucket_key: Mapped[str] = mapped_column(String(200), index=True)
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), index=True, default=utcnow
    )


class MessageModel(Base):
    __tablename__ = "messages"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    session_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("chat_sessions.id"), index=True
    )
    tenant_id: Mapped[str] = mapped_column(String(36), index=True)
    role: Mapped[str] = mapped_column(String(16))  # "user" | "assistant"
    content: Mapped[str] = mapped_column(Text)
    citations: Mapped[list] = mapped_column(JSON, default=list)
    provider: Mapped[str | None] = mapped_column(String(64), nullable=True)
    grounded: Mapped[bool] = mapped_column(Boolean, default=False)
    # P0-B: an assistant message is marked interrupted=True when its SSE
    # stream was cancelled (client disconnect / server shutdown) before the
    # final done event; such content is partial and never grounded.
    interrupted: Mapped[bool] = mapped_column(Boolean, default=False)
    # DIRECTIVE 006 Task 5: the effective language of this message (BCP-47
    # style code from the language registry) for multilingual auditing.
    language: Mapped[str | None] = mapped_column(String(16), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class SourceModel(Base):
    """Approved-source registry rows. The fail-closed permission contract from
    lightworld_ai.source_policy is applied over these rows at retrieval time."""

    __tablename__ = "sources"

    source_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    title: Mapped[str] = mapped_column(String(255))
    publisher: Mapped[str] = mapped_column(String(255))
    url: Mapped[str] = mapped_column(String(1024))
    license_reference: Mapped[str] = mapped_column(String(255))
    approved_uses: Mapped[list] = mapped_column(JSON, default=list)
    synthetic: Mapped[bool] = mapped_column(Boolean, default=False)
    status: Mapped[str] = mapped_column(String(16), default="pending")  # pending/approved/denied
    reviewer: Mapped[str] = mapped_column(String(255), default="")
    content_version: Mapped[str] = mapped_column(String(64), default="v1")
    refreshed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # DIRECTIVE 005 Task 3: sha256 of the raw payload of the last ACCEPTED
    # ingestion; identical re-submissions are detected against this value.
    ingested_sha256: Mapped[str] = mapped_column(String(64), default="")
    # DIRECTIVE 009 Task 2: Ghana sector classification + the explicit
    # licensing / commercial-use review determination. Fail-closed:
    # commercial use is NOT permitted until a reviewer records the
    # determination and rationale (public accessibility never implies
    # licensing for model training).
    sector: Mapped[str] = mapped_column(String(64), default="general")
    commercial_use_permitted: Mapped[bool] = mapped_column(
        Boolean, default=False
    )
    commercial_use_rationale: Mapped[str] = mapped_column(
        String(512), default=""
    )
    license_reviewed_by: Mapped[str] = mapped_column(String(255), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )


class SourceChunkModel(Base):
    __tablename__ = "source_chunks"
    __table_args__ = (Index("ix_chunks_source", "source_id", "ordinal"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    source_id: Mapped[str] = mapped_column(String(64), ForeignKey("sources.source_id"))
    ordinal: Mapped[int] = mapped_column(Integer)
    content: Mapped[str] = mapped_column(Text)
    embedding: Mapped[list] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class AuditEventModel(Base):
    __tablename__ = "audit_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    actor: Mapped[str] = mapped_column(String(255))
    action: Mapped[str] = mapped_column(String(64))
    detail: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class IngestionEventModel(Base):
    """DIRECTIVE 005 Task 3: immutable ingestion provenance events.

    One row per document ingestion attempt (accepted OR quarantined): raw
    content sha256, parser kind, chunk and duplicate counts, quarantine
    reasons, operator identity and timestamp. Rows are append-only from the
    application's perspective (no update path exists)."""

    __tablename__ = "ingestion_events"
    __table_args__ = (Index("ix_ingestion_source", "source_id", "created_at"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    source_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("sources.source_id")
    )
    content_version: Mapped[str] = mapped_column(String(64))
    content_sha256: Mapped[str] = mapped_column(String(64))
    parser_kind: Mapped[str] = mapped_column(String(16))
    chunk_count: Mapped[int] = mapped_column(Integer, default=0)
    duplicate_chunk_count: Mapped[int] = mapped_column(Integer, default=0)
    quarantined: Mapped[bool] = mapped_column(Boolean, default=False)
    quarantine_reasons: Mapped[list] = mapped_column(JSON, default=list)
    ingested_by: Mapped[str] = mapped_column(String(255), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class KnowledgeContentReviewModel(Base):
    """DIRECTIVE 009 Task 2: human review records for ingested content.

    A review records a human decision for one source content version
    (approved / rejected) with reviewer identity and notes. Real
    (non-synthetic) content serves retrieval ONLY for content versions
    carrying an APPROVED review; synthetic fixtures remain exempt
    (explicitly labelled development data).
    """

    __tablename__ = "knowledge_content_reviews"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    source_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("sources.source_id")
    )
    content_version: Mapped[str] = mapped_column(String(64))
    # DIRECTIVE 009 correction: approvals bind to the IMMUTABLE content
    # hash of the reviewed snapshot (plus the version above). A review
    # recorded against different content never serves: an empty string
    # is the legacy/never-ingested binding, which only serves content
    # that was never ingested (fail-closed otherwise).
    content_sha256: Mapped[str] = mapped_column(String(64), default="")
    decision: Mapped[str] = mapped_column(String(16))  # approved/rejected
    reviewer: Mapped[str] = mapped_column(String(255))
    notes: Mapped[str] = mapped_column(String(1024), default="")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow
    )


class DatasetModel(Base):
    """P1-002: rights-cleared dataset registry with provenance and integrity.

    A dataset is an immutable, versioned artifact manifest: each item carries
    its own sha256 and the whole manifest carries an artifact hash. Training
    use requires the linked source to permit TRAINING through the canonical
    fail-closed contract.

    P1-A: ``synthetic`` distinguishes synthetic development datasets from
    verified datasets. Synthetic-only results can never qualify a model for
    production promotion (enforced in research.registry.request_promotion).
    """

    __tablename__ = "datasets"

    dataset_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(255))
    version: Mapped[str] = mapped_column(String(64))
    description: Mapped[str] = mapped_column(Text, default="")
    license_reference: Mapped[str] = mapped_column(String(255))
    permitted_uses: Mapped[list] = mapped_column(JSON, default=list)
    status: Mapped[str] = mapped_column(String(16), default="registered")
    synthetic: Mapped[bool] = mapped_column(Boolean, default=True)
    source_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    provenance: Mapped[dict] = mapped_column(JSON, default=dict)
    content_manifest: Mapped[list] = mapped_column(JSON, default=list)
    artifact_sha256: Mapped[str] = mapped_column(String(64))
    item_count: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )


class ModelRecordModel(Base):
    """Model registry entry. Distinguishes provider models, upstream weights,
    adapters and Lightworld-trained weights; never claims training without
    artifacts.

    P1-A: ``version`` and ``artifact_sha256`` are the immutable model
    binding: evaluation runs record them so a result can never be reused for
    a different model version or artifact.
    """

    __tablename__ = "model_registry"

    model_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(255))
    family: Mapped[str] = mapped_column(String(255))
    weights_source: Mapped[str] = mapped_column(String(64))
    base_model: Mapped[str | None] = mapped_column(String(255), nullable=True)
    license_reference: Mapped[str] = mapped_column(String(255))
    version: Mapped[str] = mapped_column(String(64), default="v1")
    artifact_sha256: Mapped[str] = mapped_column(String(64), default="")
    parameters: Mapped[dict] = mapped_column(JSON, default=dict)
    status: Mapped[str] = mapped_column(String(32), default="registered")
    notes: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )


class ExperimentModel(Base):
    """P2: reproducible experiment manifest pinning dataset version, model
    candidate, configuration and seed. No training is executed here; the
    manifest is the reproducibility contract for any future run."""

    __tablename__ = "experiments"

    experiment_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(255))
    dataset_id: Mapped[str] = mapped_column(String(64))
    dataset_version: Mapped[str] = mapped_column(String(64))
    model_id: Mapped[str] = mapped_column(String(64))
    config: Mapped[dict] = mapped_column(JSON, default=dict)
    seed: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(16), default="recorded")
    notes: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class EvalRunModel(Base):
    """P1-005: persisted evaluation runs with full research-integrity binding.

    P1-A: every run is bound to the exact model identifier, its immutable
    artifact hash and version, the dataset identifier, version and artifact
    hash, the benchmark version and the execution configuration. A run can
    therefore never be reused to promote a different model or a different
    artifact than the one actually evaluated.
    """

    __tablename__ = "eval_runs"

    eval_run_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    experiment_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    provider: Mapped[str] = mapped_column(String(64))
    benchmark: Mapped[str] = mapped_column(String(128))
    benchmark_version: Mapped[str] = mapped_column(String(64), default="")
    model_id: Mapped[str] = mapped_column(String(64), default="")
    model_version: Mapped[str] = mapped_column(String(64), default="")
    model_artifact_sha256: Mapped[str] = mapped_column(String(64), default="")
    dataset_id: Mapped[str] = mapped_column(String(64), default="")
    dataset_version: Mapped[str] = mapped_column(String(64), default="")
    dataset_sha256: Mapped[str] = mapped_column(String(64), default="")
    execution_config: Mapped[dict] = mapped_column(JSON, default=dict)
    metrics: Mapped[dict] = mapped_column(JSON, default=dict)
    cases_total: Mapped[int] = mapped_column(Integer, default=0)
    cases_passed: Mapped[int] = mapped_column(Integer, default=0)
    passed: Mapped[bool] = mapped_column(Boolean, default=False)
    case_results: Mapped[list] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class PromotionDecisionModel(Base):
    """Promotion gate decisions. Promotion only with all gates green.

    P1-A: ``stage`` separates research-stage approval from production
    promotion. Both accepted and rejected decisions are persisted with
    machine-readable reasons; synthetic-only benchmark results can never
    qualify a model for production deployment (fail-closed in
    research.registry.request_promotion).
    """

    __tablename__ = "promotion_decisions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    model_id: Mapped[str] = mapped_column(String(64))
    eval_run_id: Mapped[str] = mapped_column(String(64))
    stage: Mapped[str] = mapped_column(String(16), default="research")
    decision: Mapped[str] = mapped_column(String(16))
    gates: Mapped[dict] = mapped_column(JSON, default=dict)
    reasons: Mapped[list] = mapped_column(JSON, default=list)
    decided_by: Mapped[str] = mapped_column(String(255))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class BenchmarkItemModel(Base):
    """LumiBench-GH item registry (P1-B).

    Items are versioned, provenance-tracked and reviewed through an explicit
    workflow (draft -> reviewed -> active/retired). ``origin`` distinguishes
    SYNTHETIC test items from VERIFIED benchmark questions: verified items
    require a non-synthetic approved source to exist (registration fails
    otherwise), so nothing in the registry can masquerade as expert-validated
    Ghanaian content. Reviewer identity is recorded from the reviewing
    platform administrator.

    DIRECTIVE 009 Task 3: ``author`` records the item's submitter so the
    INDEPENDENT-review rule is enforceable (an author can never review
    their own item).
    """

    __tablename__ = "benchmark_items"

    item_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    domain: Mapped[str] = mapped_column(String(64), index=True)
    difficulty: Mapped[int] = mapped_column(Integer, default=1)
    question: Mapped[str] = mapped_column(Text)
    expected: Mapped[dict] = mapped_column(JSON, default=dict)
    origin: Mapped[str] = mapped_column(String(16), default="synthetic")
    provenance: Mapped[dict] = mapped_column(JSON, default=dict)
    author: Mapped[str] = mapped_column(String(255), default="")
    reviewer: Mapped[str] = mapped_column(String(255), default="")
    status: Mapped[str] = mapped_column(String(16), default="draft")
    version: Mapped[str] = mapped_column(String(16), default="1")
    scoring: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )


class BenchmarkSuiteModel(Base):
    """DIRECTIVE 009 Task 3: versioned benchmark suite management.

    A suite version is an immutable, content-hashed composition of ACTIVE
    registry items with explicit VISIBILITY: ``public-dev`` suites back
    the public development benchmark; ``private-held-out`` suites back
    held-out evaluations whose item content is never exposed through any
    public surface (only aggregate metrics). Suite versions are
    append-only: the content hash binds the exact item set.
    """

    __tablename__ = "benchmark_suites"
    __table_args__ = (
        UniqueConstraint("suite_id", "version", name="uq_suite_version"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    suite_id: Mapped[str] = mapped_column(String(64), index=True)
    version: Mapped[str] = mapped_column(String(64))
    visibility: Mapped[str] = mapped_column(String(16))  # public-dev|private-held-out
    item_ids: Mapped[list] = mapped_column(JSON, default=list)
    item_count: Mapped[int] = mapped_column(Integer, default=0)
    content_sha256: Mapped[str] = mapped_column(String(64))
    notes: Mapped[str] = mapped_column(Text, default="")
    created_by: Mapped[str] = mapped_column(String(255), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class BenchmarkQualificationModel(Base):
    """DIRECTIVE 009 Task 3: genuine qualification-gate decisions.

    Every decision records the exact model binding (id, version, immutable
    artifact hash), the held-out evidence run, the contamination state of
    the held-out suite version and the fail-closed verdict. SYNTHETIC-only
    evidence can NEVER produce an approved decision (fail-closed by
    construction).
    """

    __tablename__ = "benchmark_qualifications"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    model_id: Mapped[str] = mapped_column(String(64), index=True)
    model_version: Mapped[str] = mapped_column(String(64))
    model_artifact_sha256: Mapped[str] = mapped_column(String(64))
    decision: Mapped[str] = mapped_column(String(16))  # approved|refused
    reason: Mapped[str] = mapped_column(Text, default="")
    evidence: Mapped[dict] = mapped_column(JSON, default=dict)
    decided_by: Mapped[str] = mapped_column(String(255), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class HubtelReadinessModel(Base):
    """DIRECTIVE 009 Task 6: Hubtel production contract-verification reviews.

    One row per commercial-readiness review decision (append-only): the
    Hubtel contract reference, the verified merchant/settlement accounts,
    the configured webhook secret + verified signature, the reviewed
    rates and fees, the confirmed support and dispute contacts and the
    reviewed data-processing terms. Production paid checkouts are gated
    on the LATEST decision being an approval (a later refusal
    re-closes payments immediately); with no review recorded the gate
    stays closed - production payments are never enabled by default.
    """

    __tablename__ = "hubtel_readiness_reviews"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    contract_reference: Mapped[str] = mapped_column(String(255))
    decision: Mapped[str] = mapped_column(String(16))  # approved/refused
    merchant_account_verified: Mapped[bool] = mapped_column(Boolean, default=False)
    settlement_account_verified: Mapped[bool] = mapped_column(Boolean, default=False)
    webhook_secret_configured: Mapped[bool] = mapped_column(Boolean, default=False)
    webhook_signature_verified: Mapped[bool] = mapped_column(Boolean, default=False)
    rates_and_fees_reviewed: Mapped[bool] = mapped_column(Boolean, default=False)
    support_and_dispute_contacts_confirmed: Mapped[bool] = mapped_column(
        Boolean, default=False
    )
    data_processing_terms_reviewed: Mapped[bool] = mapped_column(
        Boolean, default=False
    )
    reviewed_by: Mapped[str] = mapped_column(String(255), default="")
    notes: Mapped[str] = mapped_column(String(1024), default="")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow
    )


class PasswordResetTokenModel(Base):
    """DIRECTIVE 005 Task 5: account recovery tokens.

    One-shot, hash-stored (never plaintext) tokens with expiry. The reset
    link itself is delivered through the mailer abstraction (local
    development mailer logs it; an SMTP mailer is a deployment concern).
    """

    __tablename__ = "password_reset_tokens"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"), index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    used_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class SubscriptionModel(Base):
    """DIRECTIVE 005 Task 5: tenant subscription state.

    One subscription row per tenant (the newest one for the requested plan
    wins). ``plan`` is a catalog code (free/pro/business).

    DIRECTIVE 006 Task 1: paid subscriptions are created in ``pending``
    status and carry an ``entitlement_activated_at`` timestamp only after
    INDEPENDENTLY VERIFIED payment settlement confirms the linked payment
    transaction. Entitlement activation before verified settlement is
    impossible by construction: the quota/plan lookup filters on
    ``status == 'active'`` AND a non-null entitlement activation, so an
    unconfirmed payment can never raise a tenant's quota.

    Sandbox activations are always labelled: ``payment_provider`` records
    the provider that produced the payment intent (offline-sandbox /
    hubtel-sandbox) and the ledger records the checkout reference.
    """

    __tablename__ = "subscriptions"
    __table_args__ = (Index("ix_subscriptions_tenant", "tenant_id", "status"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("tenants.id"), index=True
    )
    plan: Mapped[str] = mapped_column(String(32))
    # pending / active / cancelled (pending = awaiting verified settlement)
    status: Mapped[str] = mapped_column(String(16), default="pending")
    payment_provider: Mapped[str] = mapped_column(String(32), default="")
    checkout_reference: Mapped[str] = mapped_column(String(255), default="")
    entitlement_activated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    current_period_start: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    current_period_end: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )


class PaymentTransactionModel(Base):
    """DIRECTIVE 006 Task 1: payment transaction lifecycle ledger.

    One row per payment intent, carrying the FULL lifecycle:

        pending -> confirmed | failed | expired | cancelled
        confirmed -> refunded

    Illegal transitions are rejected in the billing service (fail-closed).
    Columns of record:

      * ``reference``        - provider checkout reference (unique).
      * ``idempotency_key``  - caller-supplied key; replaying a subscribe
        request with the same key returns the ORIGINAL transaction instead
        of creating a duplicate charge (unique constraint enforced in SQL).
      * ``settlement_verified`` - True only after settlement has been
        confirmed through an independently verified channel (provider webhook
        with a valid HMAC signature, or a sandbox-ledger confirmation call
        that is only accepted outside production). Entitlement activation
        is gated on this flag plus the status transition to ``confirmed``.
      * ``status_history``   - append-only JSON trail of every transition
        (from, to, actor, reason, timestamp) for reconciliation and audit.
    """

    __tablename__ = "payment_transactions"
    __table_args__ = (
        Index("ix_paytxn_tenant", "tenant_id", "status"),
        Index("ix_paytxn_provider_ref", "provider", "reference"),
        # Idempotency is TENANT-SCOPED: the same caller-supplied key replayed
        # within one tenant maps to the original transaction, while distinct
        # tenants may reuse a key independently (per-account idempotency).
        Index(
            "uq_paytxn_tenant_idempotency",
            "tenant_id",
            "idempotency_key",
            unique=True,
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("tenants.id"), index=True
    )
    subscription_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("subscriptions.id"), nullable=True
    )
    plan_code: Mapped[str] = mapped_column(String(32))
    provider: Mapped[str] = mapped_column(String(32))
    reference: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=True)
    # DIRECTIVE 011 Task 1: monetary amounts are FIXED-PRECISION (exactly
    # two fractional digits) in the database - binary floating point never
    # stores pesewa-exact money. Arithmetic happens in Decimal in the
    # service layer.
    amount_ghs: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=Decimal("0.00"))
    currency: Mapped[str] = mapped_column(String(8), default="GHS")
    # DIRECTIVE 011 Task 1: EXACT payment-intent-to-invoice binding. A
    # transaction created for an invoice carries the invoice id here and
    # ``mark_paid`` refuses any transaction bound to a different invoice
    # (or to no invoice at all). Subscription checkouts keep this NULL.
    bound_invoice_id: Mapped[str | None] = mapped_column(
        String(36),
        # use_alter: this FK completes the invoices <-> payment_transactions
        # dependency CYCLE (invoices.payment_transaction_id -> payment_
        # transactions.id points back). Without use_alter the unit of work
        # can order invoice_lines BEFORE their parent invoice at flush time
        # (caught by the genuine PostgreSQL concurrency regression).
        ForeignKey("invoices.id", name="fk_paytxn_bound_invoice", use_alter=True),
        nullable=True,
        index=True,
    )

    # UoW dependency for the bound-intent co-flush path (same reason as
    # InvoiceLineModel.invoice; see DIRECTIVE 011 Task 1).
    bound_invoice: Mapped[InvoiceModel | None] = relationship(
        "InvoiceModel", foreign_keys=[bound_invoice_id]
    )
    # pending/confirmed/failed/expired/cancelled/refunded
    status: Mapped[str] = mapped_column(String(16), default="pending", index=True)
    settlement_verified: Mapped[bool] = mapped_column(Boolean, default=False)
    settlement_channel: Mapped[str] = mapped_column(String(32), default="")
    settlement_evidence: Mapped[dict] = mapped_column(JSON, default=dict)
    status_history: Mapped[list] = mapped_column(JSON, default=list)
    expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    settled_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )


class DocumentModel(Base):
    """DIRECTIVE 006 Task 2: tenant-isolated document intelligence records.

    Lifecycle: ``ready`` | ``quarantined`` | ``parse_failed``. A document is
    quarantined (and NEVER parsed or served as text) when type validation or
    the malware scan fails. Provenance (sha256, size, parser kind, scan
    verdict, injection findings) is captured at ingest and immutable.

    The blob itself lives OUTSIDE the database in the tenant-isolated,
    content-addressed store (documents.storage); the row carries only the
    digest + metadata, so deleting the row deletes the blob path deterministically.
    """

    __tablename__ = "documents"
    __table_args__ = (Index("ix_documents_tenant", "tenant_id", "created_at"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("tenants.id"), index=True
    )
    uploader_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"))
    filename: Mapped[str] = mapped_column(String(255))
    declared_extension: Mapped[str] = mapped_column(String(16))
    kind: Mapped[str] = mapped_column(String(16))  # pdf/docx/xlsx/csv/text/image
    size_bytes: Mapped[int] = mapped_column(Integer)
    sha256: Mapped[str] = mapped_column(String(64), index=True)
    # ready | quarantined | parse_failed
    status: Mapped[str] = mapped_column(String(16), default="ready")
    quarantine_reason: Mapped[str] = mapped_column(String(512), default="")
    scan_performed: Mapped[bool] = mapped_column(Boolean, default=False)
    scan_clean: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    scan_detail: Mapped[str] = mapped_column(String(512), default="")
    parser_kind: Mapped[str] = mapped_column(String(64), default="")
    parse_notes: Mapped[list] = mapped_column(JSON, default=list)
    extracted_chars: Mapped[int] = mapped_column(Integer, default=0)
    injection_findings: Mapped[list] = mapped_column(JSON, default=list)
    protected_text: Mapped[str] = mapped_column(Text, default="")
    provenance: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class UserLanguagePreferenceModel(Base):
    """DIRECTIVE 006 Task 5: per-user language preferences.

    One row per user: the primary language for conversations plus a
    fallback. Codes are validated against the language registry; preference
    selection NEVER grants capabilities (a corpus-pending language stays
    corpus-pending - see lightworld_ai.languages.registry).
    """

    __tablename__ = "user_language_preferences"

    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id"), primary_key=True
    )
    tenant_id: Mapped[str] = mapped_column(String(36), ForeignKey("tenants.id"), index=True)
    primary_language: Mapped[str] = mapped_column(String(16))
    fallback_language: Mapped[str] = mapped_column(String(16), default="en")
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class UsageEventModel(Base):
    """DIRECTIVE 005 Task 5: usage metering events.

    Append-only metered usage (one row per metered action, e.g. a completed
    chat message) consumed by quota enforcement and the admin dashboard.
    """

    __tablename__ = "usage_events"
    __table_args__ = (Index("ix_usage_tenant_kind_time", "tenant_id", "kind", "created_at"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[str] = mapped_column(String(36), ForeignKey("tenants.id"))
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"), index=True)
    kind: Mapped[str] = mapped_column(String(32))
    quantity: Mapped[int] = mapped_column(Integer, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class CodeProjectModel(Base):
    """DIRECTIVE 007 Task 3: multi-file Lumi Code projects.

    Tenant-scoped code projects. Files are versioned (bounded revision
    history) so diffs and rollbacks are honest record-level operations, not
    client-side guesses. NO model-generated code is stored here by the
    platform: generation/explanation are provider-gated interfaces that
    refuse honestly until a code-capable provider is wired.
    """

    __tablename__ = "code_projects"
    __table_args__ = (
        Index("ix_code_projects_tenant", "tenant_id", "created_at"),
        Index("uq_code_projects_tenant_name", "tenant_id", "name", unique=True),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("tenants.id"), index=True
    )
    name: Mapped[str] = mapped_column(String(128))
    description: Mapped[str] = mapped_column(String(512), default="")
    primary_language: Mapped[str] = mapped_column(String(32), default="")
    created_by: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )


class CodeFileModel(Base):
    """One file inside a code project (unique per project path)."""

    __tablename__ = "code_files"
    __table_args__ = (
        Index("ix_code_files_tenant", "tenant_id"),
        Index("uq_code_files_project_path", "project_id", "path", unique=True),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    project_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("code_projects.id", ondelete="CASCADE"), index=True
    )
    tenant_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("tenants.id"), index=True
    )
    path: Mapped[str] = mapped_column(String(255))
    language: Mapped[str] = mapped_column(String(32), default="")
    revision: Mapped[int] = mapped_column(Integer, default=1)
    size_bytes: Mapped[int] = mapped_column(Integer, default=0)
    content: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )


class CodeFileRevisionModel(Base):
    """Bounded revision history for one code file (last N kept)."""

    __tablename__ = "code_file_revisions"
    __table_args__ = (Index("ix_code_revs_file", "file_id", "revision"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    file_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("code_files.id", ondelete="CASCADE"), index=True
    )
    tenant_id: Mapped[str] = mapped_column(String(36), ForeignKey("tenants.id"))
    revision: Mapped[int] = mapped_column(Integer)
    content: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ResearchSessionModel(Base):
    """DIRECTIVE 007 Task 4: tenant research workflow sessions.

    A session organizes discovery, credibility assessment, citations,
    evidence comparison and report export. Reports are assembled
    DETERMINISTICALLY from the session's evidence inventory plus
    operator-supplied section text - no model prose is ever fabricated.
    """

    __tablename__ = "research_sessions"
    __table_args__ = (Index("ix_rsessions_tenant", "tenant_id", "created_at"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("tenants.id"), index=True
    )
    owner_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"))
    title: Mapped[str] = mapped_column(String(255))
    topic: Mapped[str] = mapped_column(String(512), default="")
    status: Mapped[str] = mapped_column(String(16), default="active")  # active/archived
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )


class ResearchCollectionModel(Base):
    """A named collection of session sources (e.g. one evidence set)."""

    __tablename__ = "research_collections"
    __table_args__ = (Index("ix_rcollections_tenant", "tenant_id"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("tenants.id"), index=True
    )
    session_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("research_sessions.id", ondelete="CASCADE"), index=True
    )
    title: Mapped[str] = mapped_column(String(255))
    description: Mapped[str] = mapped_column(String(512), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ResearchSourceModel(Base):
    """One discovered/recorded source with credibility and freshness metadata.

    Credibility is structured (tier + verification + notes), never a model
    opinion. Freshness is computed from ``retrieved_at`` at read time.
    """

    __tablename__ = "research_sources"
    __table_args__ = (
        Index("ix_rsources_tenant", "tenant_id"),
        Index("ix_rsources_session", "session_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("tenants.id"), index=True
    )
    session_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("research_sessions.id", ondelete="CASCADE"), index=True
    )
    collection_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("research_collections.id", ondelete="SET NULL"),
        nullable=True,
    )
    url: Mapped[str] = mapped_column(String(1024), default="")
    title: Mapped[str] = mapped_column(String(255))
    publisher: Mapped[str] = mapped_column(String(255), default="")
    published_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    retrieved_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow
    )
    source_type: Mapped[str] = mapped_column(String(24), default="web")
    # primary | secondary | unverified
    credibility_tier: Mapped[str] = mapped_column(String(16), default="unverified")
    credibility_verified: Mapped[bool] = mapped_column(Boolean, default=False)
    credibility_notes: Mapped[str] = mapped_column(String(512), default="")
    license_reference: Mapped[str] = mapped_column(String(255), default="")
    discovery_adapter: Mapped[str] = mapped_column(String(64), default="manual")
    # NB: attribute avoids the reserved `metadata` Declarative name; the DB
    # column is still "metadata" (see 0010_research_workflow.py).
    source_metadata: Mapped[dict] = mapped_column("metadata", JSON, default=dict)


class ResearchCitationModel(Base):
    """A formatted citation bound to a session source (deterministic style)."""

    __tablename__ = "research_citations"
    __table_args__ = (Index("ix_rcitations_session", "session_id"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("tenants.id"), index=True
    )
    session_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("research_sessions.id", ondelete="CASCADE"), index=True
    )
    source_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("research_sources.id", ondelete="CASCADE")
    )
    citation_key: Mapped[str] = mapped_column(String(32))
    style: Mapped[str] = mapped_column(String(24), default="apa-like-v1")
    formatted: Mapped[str] = mapped_column(String(1024))
    excerpt: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ResearchReportModel(Base):
    """An assembled research report (deterministic inventory + operator text)."""

    __tablename__ = "research_reports"
    __table_args__ = (Index("ix_rreports_session", "session_id"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("tenants.id"), index=True
    )
    session_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("research_sessions.id", ondelete="CASCADE"), index=True
    )
    title: Mapped[str] = mapped_column(String(255))
    sections: Mapped[list] = mapped_column(JSON, default=list)
    evidence_summary: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class MediaJobModel(Base):
    """DIRECTIVE 007 Task 6: media generation/analysis job tracking.

    A job exists ONLY when a real provider accepted it - without a
    configured provider every submit refuses honestly and NO job row is
    created, so the platform can never look like it is generating media.
    Cancellation, progress and provenance are first-class columns.
    """

    __tablename__ = "media_jobs"
    __table_args__ = (Index("ix_media_jobs_tenant", "tenant_id", "created_at"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("tenants.id"), index=True
    )
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"))
    capability: Mapped[str] = mapped_column(String(40))
    # queued/running/succeeded/failed/cancelled
    status: Mapped[str] = mapped_column(String(16), default="queued")
    progress: Mapped[int] = mapped_column(Integer, default=0)
    params: Mapped[dict] = mapped_column(JSON, default=dict)
    provider: Mapped[str] = mapped_column(String(64), default="")
    error: Mapped[str] = mapped_column(String(512), default="")
    cancel_requested: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )
    started_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    finished_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class MediaAssetModel(Base):
    """A produced media asset: tenant-isolated storage + full provenance."""

    __tablename__ = "media_assets"
    __table_args__ = (Index("ix_media_assets_tenant", "tenant_id"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("tenants.id"), index=True
    )
    job_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("media_jobs.id", ondelete="SET NULL"), nullable=True
    )
    capability: Mapped[str] = mapped_column(String(40))
    filename: Mapped[str] = mapped_column(String(255))
    media_type: Mapped[str] = mapped_column(String(64))
    sha256: Mapped[str] = mapped_column(String(64), index=True)
    size_bytes: Mapped[int] = mapped_column(Integer)
    provenance: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class AgentTaskModel(Base):
    """DIRECTIVE 007 Task 7: agent orchestration task with a persisted plan.

    Tasks never run autonomously: every step carries an explicit permission
    class, consequential steps REQUIRE a recorded human approval from a
    DIFFERENT operator than the submitter (separation of duties), and the
    engine refuses to advance a cancelled or over-budget task.
    """

    __tablename__ = "agent_tasks"
    __table_args__ = (Index("ix_agent_tasks_tenant", "tenant_id", "created_at"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("tenants.id"), index=True
    )
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"))
    title: Mapped[str] = mapped_column(String(255))
    status: Mapped[str] = mapped_column(String(24), default="planning")
    # planning | awaiting-approval | running | completed | cancelled | failed
    current_step: Mapped[int] = mapped_column(Integer, default=0)
    budget: Mapped[dict] = mapped_column(JSON, default=dict)
    error: Mapped[str] = mapped_column(String(512), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )
    finished_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class AgentStepModel(Base):
    """One planned step: a tool call with params, state and result."""

    __tablename__ = "agent_steps"
    __table_args__ = (Index("ix_agent_steps_task", "task_id", "ordinal"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    task_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("agent_tasks.id", ondelete="CASCADE"), index=True
    )
    tenant_id: Mapped[str] = mapped_column(String(36), ForeignKey("tenants.id"))
    ordinal: Mapped[int] = mapped_column(Integer)
    tool: Mapped[str] = mapped_column(String(64))
    params: Mapped[dict] = mapped_column(JSON, default=dict)
    status: Mapped[str] = mapped_column(String(24), default="pending")
    # pending | approval-required | approved | running | succeeded | failed | skipped
    result: Mapped[dict] = mapped_column(JSON, default=dict)
    validation: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )


class AgentApprovalModel(Base):
    """Human approval for one consequential step (separation of duties)."""

    __tablename__ = "agent_approvals"
    __table_args__ = (Index("ix_agent_approvals_task", "task_id"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(36), ForeignKey("tenants.id"))
    task_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("agent_tasks.id", ondelete="CASCADE"), index=True
    )
    step_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("agent_steps.id", ondelete="CASCADE")
    )
    requested_by: Mapped[str] = mapped_column(String(36))
    granted_by: Mapped[str] = mapped_column(String(36), default="")
    granted: Mapped[bool] = mapped_column(Boolean, default=False)
    scope: Mapped[str] = mapped_column(String(255), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    granted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class UserFeedbackModel(Base):
    """DIRECTIVE 010 Task 6: user feedback / incident report record.

    Beta-readiness requirement: users can report feedback and incidents
    from the product; platform administrators triage them. Tenant
    isolation is enforced at the query layer (a tenant only ever sees its
    own rows); platform admins see everything for triage.
    """

    __tablename__ = "user_feedback"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("tenants.id"), index=True
    )
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id"), index=True
    )
    kind: Mapped[str] = mapped_column(String(16))  # feedback | incident
    # bug | feature | general | billing | language | performance
    category: Mapped[str] = mapped_column(String(32))
    # low | normal | high | critical
    severity: Mapped[str] = mapped_column(String(16), default="normal")
    message: Mapped[str] = mapped_column(String(4000))
    session_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    # open | acknowledged | resolved | declined
    status: Mapped[str] = mapped_column(String(16), default="open")
    admin_response: Mapped[str] = mapped_column(String(2000), default="")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )


class InvoiceModel(Base):
    """DIRECTIVE 010 Task 7: tenant invoice record.

    Commercial infrastructure for the controlled beta: metered usage events
    and subscription plans are aggregated into customer-facing invoices with
    an explicit, fail-closed lifecycle:

        draft -> issued -> paid
        draft | issued -> void

    Honesty rules enforced in the service layer (``billing/invoices.py``):

      * ``tax_rate_bps`` is EXPLICIT input per invoice (0..3000 basis
        points) with a recorded ``tax_label`` - the platform never silently
        invents a statutory rate; finance sets it per reviewed decision.
      * ``paid`` requires a linked payment transaction that is
        ``confirmed`` AND ``settlement_verified`` (same fail-closed gate as
        subscription entitlements) and that is not already bound to
        another non-void invoice (no double-charging).
      * Voided invoices release their metered usage events; issued and
        paid invoices keep them locked (no re-billing).
    """

    __tablename__ = "invoices"
    __table_args__ = (
        Index("ix_invoices_tenant", "tenant_id", "status"),
        Index(
            "uq_invoices_tenant_live_period",
            "tenant_id",
            "period_start",
            "period_end",
            unique=True,
            postgresql_where=text("status <> 'void'"),
            sqlite_where=text("status <> 'void'"),
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("tenants.id"), index=True
    )
    invoice_number: Mapped[str] = mapped_column(String(32), unique=True, index=True)
    period_start: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    period_end: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    currency: Mapped[str] = mapped_column(String(8), default="GHS")
    # DIRECTIVE 011 Task 1: fixed-precision money (Numeric(12,2)); the
    # partial unique index below is the SQL-level backstop against
    # DUPLICATE SUBSCRIPTION-PERIOD INVOICES: for one tenant, live
    # (non-void) invoices may not repeat the same exact period. The
    # overlap exclusion constraint (Alembic, PostgreSQL) is the stronger
    # backstop over the same predicate; this index also covers
    # create_all-built databases (SQLite unit tests).
    subtotal_ghs: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=Decimal("0.00"))
    # Explicit tax: basis points (0..3000) + human label of its origin.
    tax_rate_bps: Mapped[int] = mapped_column(Integer, default=0)
    tax_label: Mapped[str] = mapped_column(String(64), default="")
    tax_ghs: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=Decimal("0.00"))
    total_ghs: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=Decimal("0.00"))
    # draft | issued | paid | void
    status: Mapped[str] = mapped_column(String(16), default="draft", index=True)
    payment_transaction_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("payment_transactions.id"), nullable=True
    )
    notes: Mapped[str] = mapped_column(String(2000), default="")
    issued_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    paid_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    voided_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    void_reason: Mapped[str] = mapped_column(String(500), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )


class InvoiceLineModel(Base):
    """DIRECTIVE 010 Task 7: one invoice line item.

    ``kind`` is ``subscription`` (the plan price for the period) or
    ``metered`` (aggregated usage events; the source usage-event ids are
    recorded so a usage event can never be billed twice). Metered unit
    prices come from the reviewed catalog in ``billing/invoices.py`` -
    today chat messages are INCLUDED in plan quotas (unit price 0.0, the
    line documents volume for capacity planning without double-billing).
    """

    __tablename__ = "invoice_lines"
    __table_args__ = (Index("ix_invoice_lines_invoice", "invoice_id"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    invoice_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("invoices.id"), index=True
    )
    # subscription | metered
    kind: Mapped[str] = mapped_column(String(16))
    description: Mapped[str] = mapped_column(String(500))
    quantity: Mapped[int] = mapped_column(Integer, default=1)
    unit_price_ghs: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=Decimal("0.00"))
    amount_ghs: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=Decimal("0.00"))
    source_usage_event_ids: Mapped[list] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    # UoW dependency: without this relationship SQLAlchemy orders INSERTs
    # by mapper class name (InvoiceLineModel < InvoiceModel), which on
    # PostgreSQL violates the FK (SQLite unit tests never enforce FKs -
    # caught by the genuine-PG concurrency regression in DIRECTIVE 011).
    invoice: Mapped[InvoiceModel] = relationship("InvoiceModel")


class BetaInviteModel(Base):
    """DIRECTIVE 010 Task 7: controlled-beta invite code.

    Platform administrators mint cohort-scoped invite codes with an
    explicit redemption cap and optional expiry; redemption requires the
    user to accept the CURRENT beta terms version (fail-closed mismatch).
    """

    __tablename__ = "beta_invites"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    code: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    cohort: Mapped[str] = mapped_column(String(64), default="")
    max_redemptions: Mapped[int] = mapped_column(Integer, default=1)
    redeemed_count: Mapped[int] = mapped_column(Integer, default=0)
    expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    revoked_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    notes: Mapped[str] = mapped_column(String(500), default="")
    created_by: Mapped[str] = mapped_column(String(255), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class BetaParticipationModel(Base):
    """DIRECTIVE 010 Task 7: one user's beta participation + consent record.

    ``terms_version`` pins WHICH beta terms the user accepted at redemption
    time (the version itself lives in ``billing/beta_program.py`` and
    docs/BETA_TERMS.md); ``status`` is ``active``, ``left`` or ``revoked``
    (revoked by an administrator through revoke_participation - the
    application-level admission gate refuses the user from that moment).
    """

    __tablename__ = "beta_participations"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id"), unique=True, index=True
    )
    tenant_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("tenants.id"), index=True
    )
    invite_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("beta_invites.id")
    )
    cohort: Mapped[str] = mapped_column(String(64), default="")
    terms_version: Mapped[str] = mapped_column(String(64))
    # active | left
    status: Mapped[str] = mapped_column(String(16), default="active", index=True)
    consented_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    left_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # DIRECTIVE 011 Task 5: participation revocation timestamp (access
    # lever for the application-level beta admission gate; the status
    # moves to 'revoked').
    revoked_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class InvoiceRefundModel(Base):
    """DIRECTIVE 011 Task 1: audited refund ledger for a PAID invoice.

    Lifecycle (fail-closed, every mutation audited):

        requested -> processed | rejected
        requested -> cancelled (operator withdrew the request)

    Honesty rules enforced in ``billing/refunds.py``:

      * only ``paid`` invoices can be refunded, and the source payment
        transaction must be the invoice's settlement transaction;
      * the currency is the invoice currency (GHS);
      * cumulative PROCESSED refunds can never exceed the amount actually
        received (the settlement-verified effective total);
      * production refuses refunds whose source settlement arrived through
        the sandbox ledger (real money is never returned against a
        simulated settlement).
    """

    __tablename__ = "invoice_refunds"
    __table_args__ = (
        Index("ix_invoice_refunds_invoice", "invoice_id", "status"),
        Index("ix_invoice_refunds_tenant", "tenant_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    invoice_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("invoices.id"), index=True
    )
    tenant_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("tenants.id"), index=True
    )
    payment_transaction_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("payment_transactions.id"), nullable=True
    )
    amount_ghs: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=Decimal("0.00"))
    currency: Mapped[str] = mapped_column(String(8), default="GHS")
    reason: Mapped[str] = mapped_column(String(500), default="")
    # requested | processed | rejected | cancelled
    status: Mapped[str] = mapped_column(String(16), default="requested", index=True)
    settlement_evidence: Mapped[dict] = mapped_column(JSON, default=dict)
    processed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )


class CreditNoteModel(Base):
    """DIRECTIVE 011 Task 1: audited credit notes against amount due.

    Lifecycle (fail-closed, every mutation audited):

        issued -> applied | void

    A credit note REDUCES an invoice's amount due: the settlement gate
    (``mark_paid``) compares the payment intent against the EFFECTIVE
    total (``total_ghs`` minus applied credit notes), so a discounted
    invoice can only be settled for its discounted amount. Applying more
    credit than the outstanding amount is refused; ``void`` releases the
    credit so it can never be spent twice.
    """

    __tablename__ = "credit_notes"
    __table_args__ = (
        Index("ix_credit_notes_tenant", "tenant_id", "status"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("tenants.id"), index=True
    )
    credit_number: Mapped[str] = mapped_column(String(32), unique=True, index=True)
    amount_ghs: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=Decimal("0.00"))
    currency: Mapped[str] = mapped_column(String(8), default="GHS")
    reason: Mapped[str] = mapped_column(String(500), default="")
    # issued | applied | void
    status: Mapped[str] = mapped_column(String(16), default="issued", index=True)
    applied_invoice_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("invoices.id"), nullable=True
    )
    applied_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    voided_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    void_reason: Mapped[str] = mapped_column(String(500), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )
