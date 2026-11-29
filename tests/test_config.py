"""Configuration fail-closed rules."""
from __future__ import annotations

import pytest

from lightworld_ai.config import Settings


class TestSettingsValidation:
    def test_production_rejects_dev_jwt_secret(self) -> None:
        with pytest.raises(ValueError, match="JWT_SECRET"):
            Settings(
                environment="production",
                database_url="postgresql+psycopg://localhost/db",
                jwt_secret="dev-only-insecure-secret-do-not-use-in-production",
            ).validate_runtime()

    def test_production_rejects_sqlite(self) -> None:
        with pytest.raises(ValueError, match="non-SQLite"):
            Settings(
                environment="production",
                database_url="sqlite+aiosqlite:///./prod.db",
                jwt_secret="real-secret-abc",
            ).validate_runtime()

    def test_dev_defaults_are_safe(self) -> None:
        settings = Settings(environment="dev")
        settings.validate_runtime()  # no raise
        assert settings.chat_provider == "deterministic-v1"

    def test_external_provider_requires_full_configuration(self) -> None:
        settings = Settings(
            environment="dev", chat_provider="openai-compatible", external_chat_url="http://x"
        )
        assert not settings.external_provider_configured
        with pytest.raises(ValueError, match="external_chat_url"):
            settings.validate_runtime()

    def test_cors_origins_parsed(self) -> None:
        settings = Settings(cors_origins="http://a.com, http://b.com")
        assert settings.cors_origin_list == ("http://a.com", "http://b.com")
