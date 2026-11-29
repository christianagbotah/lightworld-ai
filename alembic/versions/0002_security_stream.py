"""P0-A/P0-B corrections: least-privilege role default and interrupted streams.

Security changes:
  * users.role DB default is documented as least-privileged ('member'); the
    application always sets the role explicitly on insert (registration sets
    'owner', provisioning sets 'platform_admin'/'member'), so no data
    migration is required and existing tenant owners are preserved.
  * messages.interrupted marks assistant messages whose SSE stream was
    cancelled before the final done event (partial, never grounded).

Revision ID: 0002_security_stream
Revises: 0001_initial
Create Date: 2026-11-29
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0002_security_stream"
down_revision = "0001_initial"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "messages",
        sa.Column("interrupted", sa.Boolean(), nullable=False, server_default=sa.false()),
    )


def downgrade() -> None:
    op.drop_column("messages", "interrupted")
