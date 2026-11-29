"""Provider registry. The deterministic offline provider is the only default.

External HTTP providers (self-hosted open-weight inference or optional
OpenAI-compatible endpoints) are opt-in via explicit settings and are never
enabled by default. No vendor SDK is imported anywhere in this package.
"""
from __future__ import annotations

from lightworld_ai.config import Settings
from lightworld_ai.gateway.base import ChatProvider
from lightworld_ai.gateway.deterministic import DeterministicChatProvider

_DETERMINISTIC = "deterministic-v1"
_OPENAI_COMPAT = "openai-compatible"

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
    raise ValueError(f"unknown chat provider: {settings.chat_provider}")


def reset_providers() -> None:
    """Test helper."""
    _providers.clear()
