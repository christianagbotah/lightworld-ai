"""Alembic environment. URL resolution order:
1. ``-x database_url=...`` command line argument
2. ``LIGHTWORLD_DATABASE_URL`` environment variable
3. ``alembic.ini`` sqlalchemy.url

The URL must be a *sync* SQLAlchemy DSN (postgresql+psycopg://...). Migrations
run against the same authoritative schema the application uses.
"""
from __future__ import annotations

import os

from alembic import context
from sqlalchemy import engine_from_config, pool

from lightworld_ai.models import Base

config = context.config

cmd_kwargs = context.get_x_argument(as_dictionary=True)
database_url = cmd_kwargs.get("database_url") or os.environ.get(
    "LIGHTWORLD_DATABASE_URL", os.environ.get("DATABASE_URL")
)
if database_url:
    config.set_main_option("sqlalchemy.url", database_url)

target_metadata = Base.metadata


def run_migrations_offline() -> None:
    url = config.get_main_option("sqlalchemy.url")
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    with connectable.connect() as connection:
        context.configure(
            connection=connection, target_metadata=target_metadata, compare_type=True
        )
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
