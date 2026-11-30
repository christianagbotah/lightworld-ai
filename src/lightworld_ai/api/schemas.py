"""API request/response schemas (Pydantic v2)."""
from __future__ import annotations

from pydantic import BaseModel, EmailStr, Field


class RegisterRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=10, max_length=128)
    display_name: str = Field(min_length=1, max_length=255)
    # DIRECTIVE 011 Task 5: invitation-only registration while the beta
    # admission gate is enforced (LIGHTWORLD_BETA_ACCESS_ENFORCED=enforced).
    # Ignored when enforcement is off. The code is VALIDATED, not consumed:
    # the consented redemption still goes through /commercial/beta/redeem.
    beta_invite_code: str = Field(default="", max_length=64)


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)


class UserPublic(BaseModel):
    user_id: str
    tenant_id: str
    email: str
    display_name: str
    role: str


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"  # noqa: S105 - constant identifier, not a secret
    expires_in: int
    user: UserPublic


class SessionCreate(BaseModel):
    title: str | None = Field(default=None, max_length=255)


class SessionSummary(BaseModel):
    session_id: str
    title: str
    created_at: str
    updated_at: str
    message_count: int


class CitationPublic(BaseModel):
    index: int
    source_id: str
    title: str
    publisher: str
    url: str
    license_reference: str
    synthetic: bool
    excerpt: str
    score: float
    content_version: str = ""
    refreshed_at: str = ""


class MessagePublic(BaseModel):
    message_id: str
    role: str
    content: str
    citations: list[CitationPublic] = Field(default_factory=list)
    provider: str | None = None
    grounded: bool | None = None
    interrupted: bool = False
    created_at: str


class SessionDetail(BaseModel):
    session_id: str
    title: str
    created_at: str
    updated_at: str
    messages: list[MessagePublic]


class ChatRequest(BaseModel):
    session_id: str
    message: str = Field(min_length=1, max_length=4000)
    # DIRECTIVE 006 Task 5: optional language routing for this turn
    # (validated against the language registry; falls back to the user's
    # stored preference, then English). Unknown codes are recorded, never
    # guessed.
    language: str | None = Field(default=None, min_length=2, max_length=16)
    # DIRECTIVE 008 Task 6: the FILE KINDS attached to this turn (pdf,
    # xlsx, ...) - the attachments themselves live in the tenant document
    # library (upload pipeline with scan + provenance). The kinds upgrade
    # the capability routing (document / spreadsheet capabilities) without
    # any file content entering the chat stream.
    attachment_kinds: list[str] | None = Field(
        default=None, max_length=16
    )
    # DIRECTIVE 009 Task 4: TENANT-AUTHORIZED document attachments - real
    # document ids from the requesting tenant's document library. Each id
    # is resolved and authorized against the tenant's OWN documents
    # (cross-tenant references fail closed); the documents' VERIFIED
    # content becomes the turn's provider evidence context, and the
    # effective attachment kinds are DERIVED from the real documents
    # rather than trusted from client labels.
    attachment_document_ids: list[str] | None = Field(
        default=None, max_length=16
    )


class PlatformAdminProvisionRequest(BaseModel):
    """Explicit platform-admin provisioning payload.

    Only an authenticated platform administrator may use it; the target is
    addressed by email. ``grant`` False revokes the role (target returns to
    the ordinary ``member`` role).
    """

    email: EmailStr
    grant: bool = True


class SourcePublic(BaseModel):
    source_id: str
    title: str
    publisher: str
    url: str
    license_reference: str
    approved_uses: list[str]
    synthetic: bool
    status: str
    reviewer: str
    content_version: str
    refreshed_at: str
    freshness: str = "never refreshed"
    sector: str = "general"
    commercial_use_permitted: bool = False


class SourceReviewRequest(BaseModel):
    """DIRECTIVE 009 Task 2: the licensing + commercial-use review.

    The reviewer identity is derived from the authenticated
    platform-admin principal, never from the request body.
    """

    approved_uses: list[str]
    license_reference: str = Field(min_length=3, max_length=255)
    sector: str = "general"
    commercial_use_permitted: bool = False
    commercial_use_rationale: str = Field(default="", max_length=512)
    decision: str = Field(default="approve", pattern="^(approve|deny)$")


class ContentReviewRequest(BaseModel):
    """Human review decision for an ingested content version."""

    decision: str = Field(pattern="^(approved|rejected)$")
    notes: str = Field(default="", max_length=1024)
    content_version: str = Field(default="", max_length=64)


class ContentReviewPublic(BaseModel):
    id: int
    source_id: str
    content_version: str
    content_sha256: str = ""
    decision: str
    reviewer: str
    notes: str
    created_at: str


class TrainingDatasetExportRequest(BaseModel):
    """Authorized training-dataset export request (all gates enforced)."""

    source_id: str
    dataset_id: str = Field(min_length=3, max_length=64, pattern=r"^[a-z0-9-]+$")


class SourceRegisterRequest(BaseModel):
    source_id: str = Field(min_length=3, max_length=64, pattern=r"^[a-z0-9-]+$")
    title: str = Field(min_length=3, max_length=255)
    publisher: str = Field(min_length=3, max_length=255)
    url: str = Field(max_length=1024)
    license_reference: str = Field(min_length=3, max_length=255)
    proposed_uses: list[str] = Field(min_length=1)


class AcquisitionRefreshRunResponse(BaseModel):
    """DIRECTIVE 009 Task 2 completion: one acquisition-worker beat."""

    scheduled: int
    outcomes: list[AcquisitionOutcomePublic]


class AcquisitionOutcomePublic(BaseModel):
    source_id: str
    target_url: str
    status: str
    detail: str = ""
    attempts_used: int = 0
    fetched_sha256: str = ""
    chunk_count: int = 0
    content_version: str = ""
    verification_ok: bool = False
    verification_checks: dict[str, bool] = {}
    serving_allowed: bool = False
    pending_human_review: bool = False


class AcquisitionDuePublic(BaseModel):
    """A source whose freshness label makes it due for refresh."""

    source_id: str
    title: str
    url: str
    sector: str
    freshness: str


class IngestDocumentRequest(BaseModel):
    """DIRECTIVE 005 Task 3: document ingestion payload.

    ``operator`` is intentionally ABSENT: the ingesting operator is always
    the authenticated platform-admin principal.
    """

    source_id: str = Field(min_length=3, max_length=64)
    kind: str = Field(pattern=r"^(text|markdown|html)$")
    content: str = Field(min_length=1, max_length=400_000)


class IngestionEventPublic(BaseModel):
    event_id: int
    source_id: str
    content_version: str
    content_sha256: str
    parser_kind: str
    chunk_count: int
    duplicate_chunk_count: int
    quarantined: bool
    quarantine_reasons: list[str]
    ingested_by: str
    created_at: str


class IngestDocumentResponse(BaseModel):
    source_id: str
    content_version: str
    content_sha256: str
    chunk_count: int
    exact_duplicates: int
    near_duplicates: int
    quarantined: bool
    quarantine_reasons: list[str]
    skipped: bool
    freshness: str


class SourceDecisionRequest(BaseModel):
    """Approval decision payload.

    ``reviewer`` is intentionally ABSENT: the reviewer identity recorded on
    every decision is derived from the authenticated platform-admin
    principal, never from the request body (P0-A correction).
    """

    decision: str = Field(pattern="^(approve|deny)$")
    approved_uses: list[str] = Field(default_factory=list)


class HealthResponse(BaseModel):
    status: str


class ReadinessResponse(BaseModel):
    status: str
    checks: dict[str, str]
