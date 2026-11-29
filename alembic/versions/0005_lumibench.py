"""P1-B LumiBench-GH benchmark item registry table.

Revision ID: 0005_lumibench
Revises: 0004_research_integrity
Create Date: 2026-11-29
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0005_lumibench"
down_revision = "0004_research_integrity"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "benchmark_items",
        sa.Column("item_id", sa.String(64), primary_key=True),
        sa.Column("domain", sa.String(64), nullable=False),
        sa.Column("difficulty", sa.Integer(), nullable=False),
        sa.Column("question", sa.Text(), nullable=False),
        sa.Column("expected", sa.JSON(), nullable=True),
        sa.Column("origin", sa.String(16), nullable=False),
        sa.Column("provenance", sa.JSON(), nullable=True),
        sa.Column("reviewer", sa.String(255), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("version", sa.String(16), nullable=False),
        sa.Column("scoring", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_benchmark_items_domain", "benchmark_items", ["domain"])


def downgrade() -> None:
    op.drop_index("ix_benchmark_items_domain", table_name="benchmark_items")
    op.drop_table("benchmark_items")
