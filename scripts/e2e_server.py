"""Launch a REAL uvicorn server for genuine browser-to-FastAPI E2E tests.

Used by tests/browser/test_browser_e2e.py (Playwright drives a real Chromium
against this genuine HTTP server - no ASGI in-process shortcut). The server
uses an isolated dev SQLite database with the labelled synthetic fixtures
seeded, exactly like the unit-test apps.

Environment:
  E2E_PORT  - port to bind (default 8137)
  E2E_DB    - database file path (default: a fresh temp file)
  E2E_CORS_ORIGINS - comma-separated origins allowed by CORS (default:
      the standard localhost:3000 development origins). The rendered-UI E2E
      suite serves the built Next.js frontend on a dynamic port and passes
      that origin here.
  E2E_SLOW_STREAM_MS - delay in milliseconds between streamed deltas
      (default 0 = unpaced). The deterministic provider streams a complete
      answer in well under a second; pacing makes interruption tests (Stop
      button / client disconnect mid-stream) deterministic instead of racy.
      Pacing is a TEST RUNTIME property only - production wiring never sets
      it.
"""
from __future__ import annotations

import asyncio
import os
import tempfile

E2E_JWT_SECRET = "e2e-test-secret-0123456789abcdef-0123456789abcdef"


def _database_url() -> str:
    explicit = os.environ.get("E2E_DB")
    if explicit:
        path = explicit
    else:
        handle, path = tempfile.mkstemp(suffix=".db", prefix="lwa-e2e-")
        os.close(handle)
        os.remove(path)
    return f"sqlite+aiosqlite:///{path}"


def _paced_provider(provider, delay_seconds: float):  # type: ignore[no-untyped-def]
    """Wrap a ChatProvider so each delta event is spaced by delay_seconds."""
    from lightworld_ai.gateway.base import DeltaEvent

    class _Paced:
        name = f"paced-{provider.name}"
        attestation = provider.attestation

        async def generate(self, question, context, history):  # type: ignore[no-untyped-def]
            async for event in provider.generate(question, context, history):
                if isinstance(event, DeltaEvent):
                    await asyncio.sleep(delay_seconds)
                yield event

    return _Paced()


def main() -> None:
    port = int(os.environ.get("E2E_PORT", "8137"))
    import uvicorn

    from lightworld_ai.api.app import create_app
    from lightworld_ai.config import Settings
    from lightworld_ai.db import init_dev_tables
    from lightworld_ai.knowledge.registry import seed_synthetic_fixtures

    settings = Settings(
        environment="dev",
        database_url=_database_url(),
        jwt_secret=E2E_JWT_SECRET,
        chat_rate_limit_per_minute=200,
        cors_origins=os.environ.get(
            "E2E_CORS_ORIGINS", "http://localhost:3000,http://127.0.0.1:3000"
        ),
    )
    app = create_app(settings)

    delay_ms = float(os.environ.get("E2E_SLOW_STREAM_MS", "0"))
    if delay_ms > 0:
        app.state.chat_provider = _paced_provider(
            app.state.chat_provider, delay_ms / 1000.0
        )

    async def _seed() -> None:
        await init_dev_tables(app.state.engine)
        factory = app.state.session_factory
        async with factory() as session:
            await seed_synthetic_fixtures(session)
            await session.commit()
        await app.state.engine.dispose()

    asyncio.run(_seed())

    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")


if __name__ == "__main__":
    main()
