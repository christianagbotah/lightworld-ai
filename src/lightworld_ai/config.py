"""Application settings with fail-closed validation for production."""
from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_DEV_JWT_SECRET = "dev-only-insecure-secret-do-not-use-in-production"  # noqa: S105 - explicit dev default

DEFAULT_CORS_ORIGINS = (
    "http://localhost:3000",
    "http://127.0.0.1:3000",
)


class Settings(BaseSettings):
    """Runtime configuration, loaded from environment variables.

    Fail-closed rules:
    * ``environment == production`` requires an explicit ``jwt_secret``; the
      development default is rejected.
    * The external chat provider is never enabled implicitly: it requires the
      provider name AND its endpoint AND a key. The deterministic offline
      provider is the only default.
    """

    model_config = SettingsConfigDict(env_prefix="LIGHTWORLD_", env_file=".env", extra="ignore")

    environment: str = Field(default="dev", pattern="^(dev|staging|production)$")
    database_url: str = Field(default="sqlite+aiosqlite:///./lightworld_dev.db")

    jwt_secret: str = Field(default=_DEV_JWT_SECRET)
    jwt_algorithm: str = "HS256"
    jwt_ttl_minutes: int = Field(default=60, ge=1)

    chat_provider: str = Field(default="deterministic-v1")
    external_chat_url: str | None = None
    external_chat_key: str | None = None
    external_chat_model: str | None = None
    # DIRECTIVE 005 Task 4: local open-weight inference gateway. Opt-in
    # exactly like the external provider: full identity tuple plus the
    # independent-verification flag. Never the default.
    local_inference_url: str | None = None
    local_model_identity: str | None = None
    local_model_version: str | None = None
    local_model_artifact_sha256: str | None = None
    local_tokenizer_revision: str | None = None
    local_runtime_config_sha256: str | None = None
    local_inference_key: str = Field(default="")
    local_served_model_alias: str | None = None
    # DIRECTIVE 006 Task 4: TWO-TIER weight evidence. The artifact/tokenizer
    # hashes recorded at provisioning are OPERATOR-ATTESTED; only this flag
    # - set after an operator independently re-computed the artifact hash
    # from the weight files - upgrades the evidence to independently
    # verified. A verified SERVED MODEL NAME can never set it.
    weights_independently_verified: bool = Field(default=False)
    local_tokenizer_sha256: str | None = None
    # DIRECTIVE 007 Task 5: runtime verification BEYOND flags. The operator
    # configures where the weights/tokenizer actually live so the runtime
    # can INDEPENDENTLY hash them; ``require_independent_weight_verification``
    # makes the gateway REFUSE traffic unless on-disk verification is
    # recorded, matching and fresh (stale == refused). Flags alone can
    # never upgrade evidence.
    local_model_weights_dir: str | None = None
    local_tokenizer_dir: str | None = None
    runtime_verification_max_age_seconds: int = Field(default=3600, ge=60)
    require_independent_weight_verification: bool = Field(default=False)
    # DIRECTIVE 005 Task 4: adapter-training execution runtime. ABSENT by
    # default - the training execution interface refuses (and audits) every
    # request until an operator configures a real local training runtime.
    local_training_url: str | None = None
    local_training_key: str = Field(default="")
    # DIRECTIVE 006 Task 4: explicit execution authorization + resource caps
    # for training jobs. Disabled by default; resource caps bound every
    # validated training manifest regardless of the runtime's own limits.
    training_execution_authorized: bool = Field(default=False)
    training_max_gpu_hours: float = Field(default=24.0, gt=0)
    training_max_memory_gb: float = Field(default=256.0, gt=0)
    # DIRECTIVE 006 Task 1: configurable secure email delivery. The
    # development console mailer is the default (it logs links; nothing is
    # transmitted). A real SMTP mailer requires the FULL configuration below
    # AND the explicit ``email_delivery_verified`` flag set by an operator
    # after verifying the delivery contract - fail-closed, like every other
    # external integration on this platform.
    smtp_host: str | None = None
    smtp_port: int = Field(default=587, ge=1, le=65535)
    smtp_username: str | None = None
    smtp_password: str | None = None
    smtp_from: str = Field(default="no-reply@lightworld.local")
    smtp_use_tls: bool = Field(default=True)
    email_delivery_verified: bool = Field(default=False)
    # DIRECTIVE 006 Task 2: document intelligence. Uploads are tenant-
    # isolated, size-limited and validated (extension + magic bytes); the
    # malware scanner interface defaults to the honest "none" (scan skipped
    # and labelled); clamd (ClamAV TCP INSTREAM) is an operator opt-in whose
    # unreachability quarantines uploads - fail-closed.
    documents_max_bytes: int = Field(default=20 * 1024 * 1024, ge=1024)
    documents_storage_root: str = Field(default="./data/documents")
    malware_scanner: str = Field(default="none", pattern="^(none|clamav-tcp|signature)$")
    clamav_host: str | None = None
    clamav_port: int = Field(default=3310, ge=1, le=65535)
    # DIRECTIVE 005 Task 5: payment providers. The offline sandbox is the
    # default (no network, no credentials, no real money); Hubtel's sandbox
    # API is an explicitly enabled opt-in requiring sandbox credentials.
    payment_provider: str = Field(default="offline-sandbox")
    hubtel_sandbox_client_id: str | None = None
    hubtel_sandbox_client_secret: str | None = None
    hubtel_sandbox_callback_url: str | None = None
    hubtel_sandbox_enabled: bool = Field(default=False)
    # DIRECTIVE 009 Task 6: the Hubtel PRODUCTION provider is doubly gated
    # - full production credentials + webhook secret + the explicit
    # enable flag here, PLUS the recorded, approved contract-verification
    # review (billing/compliance.py) enforced by the subscribe path.
    hubtel_production_client_id: str | None = None
    hubtel_production_client_secret: str | None = None
    hubtel_production_webhook_secret: str | None = None
    hubtel_production_callback_url: str | None = None
    hubtel_production_enabled: bool = Field(default=False)
    # DIRECTIVE 005 Task 3 (embedding provider abstraction): external
    # embedding endpoints are opt-in with the SAME fail-closed gates as the
    # chat provider - full endpoint/key/model configuration plus the
    # independent-verification flag. Default: deterministic offline hashing.
    embedding_provider: str = Field(default="hashing-128-v1")
    external_embedding_url: str | None = None
    external_embedding_key: str | None = None
    external_embedding_model: str | None = None
    # P0-C correction: external inference remains DISABLED until it has been
    # independently verified. Even a fully configured external endpoint is
    # refused unless this flag is explicitly set true by an operator after
    # completing the verification checklist in docs/THREAT_MODEL.md.
    external_inference_verified: bool = Field(default=False)

    # DIRECTIVE 007 Task 4: external research web discovery. The
    # approved-registry adapter is always real; an external search provider
    # requires the URL AND operator verification (fail-closed), otherwise
    # the interface refuses honestly and fabricates nothing.
    research_web_search_url: str | None = None
    research_web_search_verified: bool = Field(default=False)
    # DIRECTIVE 007 Task 3: Lumi Code sandboxed execution. The platform
    # NEVER runs tenant code in its own process. Execution forwards to an
    # EXTERNAL operator-operated sandbox only when the URL is configured
    # AND the operator has verified the sandbox's isolation contract
    # (fail-closed like every external integration).
    code_sandbox_url: str | None = None
    code_sandbox_api_key: str = Field(default="")
    code_sandbox_verified: bool = Field(default=False)
    # DIRECTIVE 007 Task 3: GitHub integration (READ-ONLY public metadata,
    # credential-free). Disabled by default; enabling it never permits
    # writes, token storage or private-repo access.
    github_integration_enabled: bool = Field(default=False)

    # DIRECTIVE 007 Task 6: media (Studio/Voice/Vision) budgets. Providers
    # are registered explicitly at runtime; these caps bound jobs and asset
    # storage per tenant regardless of provider.
    media_max_concurrent_jobs: int = Field(default=2, ge=1)
    media_max_jobs_per_day: int = Field(default=20, ge=1)
    media_max_asset_bytes: int = Field(default=50 * 1024 * 1024, ge=1024)
    media_storage_root: str = Field(default="./data/media")

    # DIRECTIVE 004-B: production model promotion stays DISABLED until
    # genuine model weights have been independently evaluated against
    # verified held-out benchmarks. Fail-closed: even a fully passing,
    # verified-scope evaluation cannot promote to production while this is
    # false. Enabling it requires the independent verification evidence
    # described in docs/THREAT_MODEL.md and docs/EXECUTION_BACKLOG.md.
    production_promotion_enabled: bool = Field(default=False)

    chat_rate_limit_per_minute: int = Field(default=20, ge=1)
    # DIRECTIVE 006 Task 6: generic per-IP request limiter (defence in depth
    # beyond the chat limiter and the login/recovery throttles). Per-process
    # by design (documented placeholder for a durable quota service).
    global_rate_limit_per_minute: int = Field(default=600, ge=10)
    # DIRECTIVE 008 Task 7: distributed rate-limit backend. "distributed"
    # counts against the shared database window (every process/replica
    # enforces ONE limit); "memory" keeps the labelled per-process
    # placeholder (dev-only, explicitly chosen).
    rate_limit_backend: Literal["distributed", "memory"] = "distributed"
    global_rate_limit_exempt_paths: str = Field(
        default="/api/v1/health,/api/v1/ready",
        description="Comma-separated paths exempt from the global limiter.",
    )

    cors_origins: str = Field(default=",".join(DEFAULT_CORS_ORIGINS))
    auto_create_tables: bool = Field(default=True)

    # DIRECTIVE 011 Task 5: application-level controlled-beta admission
    # enforcement. "enforced" mounts the beta access gate middleware
    # (every authenticated /api/v1 request requires an ACTIVE beta
    # participation; registration becomes invitation-only). "off" (the
    # default) keeps normal access. Enabling this does NOT authorize any
    # deployment - the beta deployment gates stay binding.
    beta_access_enforcement: Literal["off", "enforced"] = Field(
        default="off",
        description="Application-level controlled-beta admission gate.",
    )

    @field_validator("environment")
    @classmethod
    def _lower(cls, value: str) -> str:
        return value.strip().lower()

    @property
    def cors_origin_list(self) -> tuple[str, ...]:
        return tuple(o.strip() for o in self.cors_origins.split(",") if o.strip())

    @property
    def external_provider_configured(self) -> bool:
        return bool(
            self.external_chat_url
            and self.external_chat_key
            and self.external_chat_model
        )

    @property
    def smtp_fully_configured(self) -> bool:
        return bool(
            self.smtp_host
            and self.smtp_username
            and self.smtp_password
            and self.smtp_from
        )

    def validate_runtime(self) -> None:
        """Apply fail-closed production rules. Raises ValueError on violation."""
        if self.environment == "production":
            if self.jwt_secret == _DEV_JWT_SECRET:
                raise ValueError(
                    "production requires LIGHTWORLD_JWT_SECRET to be set explicitly"
                )
            if self.database_url.startswith("sqlite"):
                raise ValueError(
                    "production requires a non-SQLite LIGHTWORLD_DATABASE_URL"
                )
            if self.smtp_fully_configured and not self.email_delivery_verified:
                raise ValueError(
                    "production SMTP email delivery is configured but not "
                    "verified: set LIGHTWORLD_EMAIL_DELIVERY_VERIFIED=true only "
                    "after the delivery contract has been independently checked"
                )
        if self.chat_provider == "openai-compatible":
            if not self.external_provider_configured:
                raise ValueError(
                    "chat_provider=openai-compatible requires external_chat_url, "
                    "external_chat_key and external_chat_model"
                )
            if not self.external_inference_verified:
                raise ValueError(
                    "chat_provider=openai-compatible is disabled until "
                    "LIGHTWORLD_EXTERNAL_INFERENCE_VERIFIED=true is set by an "
                    "operator after independent verification (see "
                    "docs/THREAT_MODEL.md)"
                )
        if self.embedding_provider == "openai-compatible":
            if not (
                self.external_embedding_url
                and self.external_embedding_key
                and self.external_embedding_model
            ):
                raise ValueError(
                    "embedding_provider=openai-compatible requires "
                    "external_embedding_url, external_embedding_key and "
                    "external_embedding_model"
                )
            if not self.external_inference_verified:
                raise ValueError(
                    "embedding_provider=openai-compatible is disabled until "
                    "LIGHTWORLD_EXTERNAL_INFERENCE_VERIFIED=true is set by an "
                    "operator after independent verification (see "
                    "docs/THREAT_MODEL.md)"
                )
        if self.chat_provider == "local-open-weight":
            required = (
                self.local_inference_url,
                self.local_model_identity,
                self.local_model_version,
                self.local_model_artifact_sha256,
                self.local_tokenizer_revision,
                self.local_runtime_config_sha256,
            )
            if not all(required):
                raise ValueError(
                    "chat_provider=local-open-weight requires local_inference_url, "
                    "local_model_identity, local_model_version, "
                    "local_model_artifact_sha256, local_tokenizer_revision and "
                    "local_runtime_config_sha256"
                )
            if not self.external_inference_verified:
                raise ValueError(
                    "chat_provider=local-open-weight is disabled until "
                    "LIGHTWORLD_EXTERNAL_INFERENCE_VERIFIED=true is set by an "
                    "operator after independent verification (see "
                    "docs/THREAT_MODEL.md)"
                )
        if self.payment_provider == "hubtel-sandbox":
            if not self.hubtel_sandbox_enabled:
                raise ValueError(
                    "payment_provider=hubtel-sandbox is disabled until "
                    "LIGHTWORLD_HUBTEL_SANDBOX_ENABLED=true is set by an "
                    "operator with Hubtel sandbox credentials"
                )
            if not (
                self.hubtel_sandbox_client_id
                and self.hubtel_sandbox_client_secret
            ):
                raise ValueError(
                    "payment_provider=hubtel-sandbox requires "
                    "hubtel_sandbox_client_id and hubtel_sandbox_client_secret"
                )
        if self.payment_provider == "hubtel-production":
            if not self.hubtel_production_enabled:
                raise ValueError(
                    "payment_provider=hubtel-production is disabled until "
                    "LIGHTWORLD_HUBTEL_PRODUCTION_ENABLED=true is set by an "
                    "operator with production credentials AND the approved "
                    "contract-verification review recorded"
                )
            if not (
                self.hubtel_production_client_id
                and self.hubtel_production_client_secret
            ):
                raise ValueError(
                    "payment_provider=hubtel-production requires "
                    "hubtel_production_client_id and "
                    "hubtel_production_client_secret"
                )
            if not self.hubtel_production_webhook_secret:
                raise ValueError(
                    "payment_provider=hubtel-production requires "
                    "hubtel_production_webhook_secret (settlement is only "
                    "ever confirmed through an HMAC-verified webhook)"
                )
        if self.code_sandbox_url and not self.code_sandbox_verified:
            raise ValueError(
                "LIGHTWORLD_CODE_SANDBOX_URL is configured but the sandbox "
                "isolation contract has not been verified: set "
                "LIGHTWORLD_CODE_SANDBOX_VERIFIED=true only after an "
                "operator has independently verified the sandbox"
            )


@lru_cache
def get_settings() -> Settings:
    settings = Settings()
    settings.validate_runtime()
    return settings
