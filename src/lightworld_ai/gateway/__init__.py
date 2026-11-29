"""Model gateway: provider-independent chat and embedding interfaces."""
from lightworld_ai.gateway.base import (
    ChatProvider,
    CitationEvent,
    DeltaEvent,
    DoneEvent,
    EmbeddingProvider,
    RetrievedChunk,
    SourceInfo,
)
from lightworld_ai.gateway.deterministic import DeterministicChatProvider
from lightworld_ai.gateway.registry import build_chat_provider, register_provider, reset_providers

__all__ = [
    "ChatProvider",
    "CitationEvent",
    "DeltaEvent",
    "DeterministicChatProvider",
    "DoneEvent",
    "EmbeddingProvider",
    "RetrievedChunk",
    "SourceInfo",
    "build_chat_provider",
    "register_provider",
    "reset_providers",
]
