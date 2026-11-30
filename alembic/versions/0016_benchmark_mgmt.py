"""DIRECTIVE 009 Task 3: LumiBench-GH comprehensive benchmark management.

  * benchmark_items.author: the item's submitter, enabling the
    INDEPENDENT-review rule (an author can never review their own
    item; the reviewer is always a different identity).
  * benchmark_suites: versioned, content-hashed suite compositions
    with explicit visibility - public-dev (the public development
    benchmark) versus private-held-out (held-out evaluations whose
    item content is never exposed through any public surface; only
    aggregate metrics ever leave the gate).
  * benchmark_qualifications: genuine qualification-gate decisions,
    each bound to the exact model (id + version + immutable artifact
    hash), the held-out evidence run and the contamination state.
    Synthetic-only evidence can never produce an approved decision.

Revision ID: 0016_benchmark_mgmt
Revises: 0015_content_hash_binding
Create Date: 2026-11-30
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0016_benchmark_mgmt"
down_revision = "0015_content_hash_binding"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "benchmark_items",
        sa.Column("author", sa.String(255), nullable=False, server_default=""),
    )
    op.create_table(
        "benchmark_suites",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("suite_id", sa.String(64), nullable=False, index=True),
        sa.Column("version", sa.String(64), nullable=False),
        sa.Column("visibility", sa.String(16), nullable=False),
        sa.Column("item_ids", sa.JSON(), nullable=False),
        sa.Column("item_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("content_sha256", sa.String(64), nullable=False),
        sa.Column("notes", sa.Text(), nullable=False, server_default=""),
        sa.Column("created_by", sa.String(255), nullable=False, server_default=""),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.UniqueConstraint("suite_id", "version", name="uq_suite_version"),
    )
    op.create_table(
        "benchmark_qualifications",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("model_id", sa.String(64), nullable=False, index=True),
        sa.Column("model_version", sa.String(64), nullable=False),
        sa.Column("model_artifact_sha256", sa.String(64), nullable=False),
        sa.Column("decision", sa.String(16), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False, server_default=""),
        sa.Column("evidence", sa.JSON(), nullable=False),
        sa.Column("decided_by", sa.String(255), nullable=False, server_default=""),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
    )


def downgrade() -> None:
    op.drop_table("benchmark_qualifications")
    op.drop_table("benchmark_suites")
    op.drop_column("benchmark_items", "author")
