"""Provider registry. The deterministic offline provider is the only default.

External HTTP providers (self-hosted open-weight inference or optional
OpenAI-compatible endpoints) are opt-in via explicit settings and are never
enabled by default. No vendor SDK is imported anywhere in this package.

DIRECTIVE 005 Task 4: the same discipline applies to EMBEDDING providers —
``build_embedding_provider`` returns the deterministic offline hashing
embedder unless an external embedding endpoint is fully configured AND
independently verified, mirroring the chat-provider gate.
"""
from __future__ import annotations

from lightworld_ai.config import Settings
from lightworld_ai.gateway.base import ChatProvider, EmbeddingProvider
from lightworld_ai.gateway.deterministic import DeterministicChatProvider

_DETERMINISTIC = "deterministic-v1"
_OPENAI_COMPAT = "openai-compatible"
_LOCAL_OPEN_WEIGHT = "local-open-weight"
_HASHING = "hashing-128-v1"

_providers: dict[str, ChatProvider] = {}


def register_provider(provider: ChatProvider) -> None:
    _providers[provider.name] = provider


def get_provider(name: str) -> ChatProvider | None:
    return _providers.get(name)


def build_chat_provider(settings: Settings) -> ChatProvider:
    """Build the configured chat provider. Fails closed on partial configuration."""
    if settings.chat_provider == _DETERMINISTIC:
        if _DETERMINISTIC in _providers:
            return _providers[_DETERMINISTIC]
        provider = DeterministicChatProvider()
        register_provider(provider)
        return provider
    if settings.chat_provider == _OPENAI_COMPAT:
        # Optional path: explicit configuration required; never the default.
        # P0-C: additionally requires the explicit independent-verification
        # flag; without it the external provider cannot be built at all.
        from lightworld_ai.gateway.external import OpenAICompatibleChatProvider

        if not settings.external_provider_configured:
            raise ValueError("external provider selected but not configured")
        if not settings.external_inference_verified:
            raise ValueError(
                "external provider selected but external inference is not "
                "independently verified; refusing to build"
            )
        return OpenAICompatibleChatProvider(
            base_url=settings.external_chat_url or "",
            api_key=settings.external_chat_key or "",
            model=settings.external_chat_model or "",
        )
    if settings.chat_provider == _LOCAL_OPEN_WEIGHT:
        # DIRECTIVE 005 Task 4: local open-weight inference gateway. The
        # configuration is already fully validated by Settings.validate_runtime
        # (full identity tuple + independent-verification flag).
        from lightworld_ai.gateway.local import LocalOpenWeightGateway

        return LocalOpenWeightGateway(
            endpoint=settings.local_inference_url or "",
            model_identity=settings.local_model_identity or "",
            model_version=settings.local_model_version or "",
            artifact_sha256=settings.local_model_artifact_sha256 or "",
            tokenizer_revision=settings.local_tokenizer_revision or "",
            runtime_config_sha256=settings.local_runtime_config_sha256 or "",
            api_key=settings.local_inference_key,
            served_model_alias=settings.local_served_model_alias,
            # DIRECTIVE 006 Task 4: two-tier weight evidence + tokenizer
            # content hash + server-authentication expectation.
            tokenizer_sha256=settings.local_tokenizer_sha256 or "",
            weights_independently_verified=bool(
                settings.weights_independently_verified
            ),
            server_authentication_required=bool(settings.local_inference_key),
            # DIRECTIVE 007 Task 5: enforcement beyond flags.
            require_independent_verification=bool(
                settings.require_independent_weight_verification
            ),
            verification_max_age_seconds=int(
                settings.runtime_verification_max_age_seconds
            ),
        )
    raise ValueError(f"unknown chat provider: {settings.chat_provider}")


def reset_providers() -> None:
    """Test helper."""
    _providers.clear()


def build_embedding_provider(settings: Settings) -> EmbeddingProvider:
    """Build the configured embedding provider (fail-closed, same gates).

    Default and only no-configuration option: the deterministic offline
    hashing embedder. An external embedding endpoint (OpenAI-compatible
    ``/v1/embeddings``) requires the full endpoint/key/model configuration
    AND the same independent-verification flag as the chat provider — a
    partially configured or unverified external embedder is refused, never
    silently substituted with something else.
    """
    embedding_provider = getattr(settings, "embedding_provider", _HASHING)
    if embedding_provider == _HASHING:
        # Lazy import: knowledge.retrieval imports this package, so a module
        # level import would create a cycle.
        from lightworld_ai.knowledge.retrieval import HashingEmbedder

        return HashingEmbedder()
    if embedding_provider == _OPENAI_COMPAT:
        from lightworld_ai.gateway.external import OpenAICompatibleEmbeddingProvider

        if not (
            getattr(settings, "external_embedding_url", None)
            and getattr(settings, "external_embedding_key", None)
            and getattr(settings, "external_embedding_model", None)
        ):
            raise ValueError(
                "embedding_provider=openai-compatible requires external "
                "embedding url, key and model"
            )
        if not settings.external_inference_verified:
            raise ValueError(
                "external embedding provider selected but inference is not "
                "independently verified; refusing to build"
            )
        return OpenAICompatibleEmbeddingProvider(
            base_url=settings.external_embedding_url or "",
            api_key=settings.external_embedding_key or "",
            model=settings.external_embedding_model or "",
        )
    raise ValueError(f"unknown embedding provider: {embedding_provider}")
