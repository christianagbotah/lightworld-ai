"""DIRECTIVE 008 Task 7 schema: distributed rate limiting.

0013_d008_rate_limits.py

Adds:
  * rate_limit_hits - the durable sliding-window store shared by every
    API process/replica (the per-process in-memory limiter was the
    documented P0 placeholder; production enforcement now counts
    against ONE window in the database).

Revision ID: 0013_rate_limits
Revises: 0012_agents
"""

import sqlalchemy as sa
from alembic import op

revision = "0013_rate_limits"
down_revision = "0012_agents"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "rate_limit_hits",
        sa.Column("id", sa.BigInteger(), autoincrement=True),
        sa.Column("bucket_key", sa.String(200), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_rate_limit_hits_bucket_key", "rate_limit_hits", ["bucket_key"]
    )
    op.create_index(
        "ix_rate_limit_hits_occurred_at", "rate_limit_hits", ["occurred_at"]
    )


def downgrade() -> None:
    op.drop_index("ix_rate_limit_hits_occurred_at", table_name="rate_limit_hits")
    op.drop_index("ix_rate_limit_hits_bucket_key", table_name="rate_limit_hits")
    op.drop_table("rate_limit_hits")
