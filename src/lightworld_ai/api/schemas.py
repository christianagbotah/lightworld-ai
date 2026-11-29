"""API request/response schemas (Pydantic v2)."""
from __future__ import annotations

from pydantic import BaseModel, EmailStr, Field


class RegisterRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=10, max_length=128)
    display_name: str = Field(min_length=1, max_length=255)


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


class SourceRegisterRequest(BaseModel):
    source_id: str = Field(min_length=3, max_length=64, pattern=r"^[a-z0-9-]+$")
    title: str = Field(min_length=3, max_length=255)
    publisher: str = Field(min_length=3, max_length=255)
    url: str = Field(max_length=1024)
    license_reference: str = Field(min_length=3, max_length=255)
    proposed_uses: list[str] = Field(min_length=1)


class SourceDecisionRequest(BaseModel):
    decision: str = Field(pattern="^(approve|deny)$")
    reviewer: str = Field(min_length=1, max_length=255)
    approved_uses: list[str] = Field(default_factory=list)


class HealthResponse(BaseModel):
    status: str


class ReadinessResponse(BaseModel):
    status: str
    checks: dict[str, str]
