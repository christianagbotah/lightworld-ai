"""Development bootstrap: create tables and seed synthetic fixtures.

Usage:
    python scripts/bootstrap_dev.py

Reads LIGHTWORLD_DATABASE_URL (defaults to a local SQLite development file).
Synthetic fixtures are clearly labelled; verified sources require the
approval workflow.
"""
from __future__ import annotations

import asyncio
import sys

sys.path.insert(0, "src")

from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from lightworld_ai.db import init_dev_tables
from lightworld_ai.knowledge.registry import seed_synthetic_fixtures


async def main() -> None:
    from lightworld_ai.config import Settings

    settings = Settings()
    engine = create_async_engine(settings.database_url)
    await init_dev_tables(engine)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as session:
        seeded = await seed_synthetic_fixtures(session)
        await session.commit()
    await engine.dispose()
    print(f"Bootstrap complete. Synthetic fixture sources ready: {len(seeded)}")


if __name__ == "__main__":
    asyncio.run(main())
