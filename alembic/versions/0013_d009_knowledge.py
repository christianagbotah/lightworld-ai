"""DIRECTIVE 009 Task 2: Ghana National Knowledge Engine schema.

  * sources.sector: the Ghanaian sector classification (education,
    agriculture, economics, business, law, healthcare, engineering,
    taxation, public-services, ...) recorded at review time.
  * sources.commercial_use_permitted / commercial_use_rationale /
    license_reviewed_by: the explicit LICENSING + COMMERCIAL-USE review
    determination. Fail-closed default: commercial use NOT permitted
    until a reviewer records the determination and rationale (publicly
    accessible information is never automatically licensed).
  * knowledge_content_reviews: human review records for ingested
    content versions (approved/rejected + reviewer + notes). Real
    (non-synthetic) content serves retrieval ONLY after an approving
    review; synthetic fixtures remain exempt (labelled dev data).

Revision ID: 0013_d009_knowledge
Revises: 0012_agent_tasks
Create Date: 2026-11-30
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0013_d009_knowledge"
down_revision = "0012_agent_tasks"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "sources",
        sa.Column("sector", sa.String(64), nullable=False, server_default="general"),
    )
    op.add_column(
        "sources",
        sa.Column(
            "commercial_use_permitted", sa.Boolean(), nullable=False,
            server_default=sa.false(),
        ),
    )
    op.add_column(
        "sources",
        sa.Column(
            "commercial_use_rationale", sa.String(512), nullable=False,
            server_default="",
        ),
    )
    op.add_column(
        "sources",
        sa.Column("license_reviewed_by", sa.String(255), nullable=False, server_default=""),
    )
    op.create_table(
        "knowledge_content_reviews",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column(
            "source_id",
            sa.String(64),
            sa.ForeignKey("sources.source_id"),
            nullable=False,
        ),
        sa.Column("content_version", sa.String(64), nullable=False),
        # approved / rejected
        sa.Column("decision", sa.String(16), nullable=False),
        sa.Column("reviewer", sa.String(255), nullable=False),
        sa.Column("notes", sa.String(1024), nullable=False, server_default=""),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
    )
    op.create_index(
        "ix_content_reviews_source",
        "knowledge_content_reviews",
        ["source_id", "content_version"],
    )


def downgrade() -> None:
    op.drop_index("ix_content_reviews_source", table_name="knowledge_content_reviews")
    op.drop_table("knowledge_content_reviews")
    op.drop_column("sources", "license_reviewed_by")
    op.drop_column("sources", "commercial_use_rationale")
    op.drop_column("sources", "commercial_use_permitted")
    op.drop_column("sources", "sector")
