"""DIRECTIVE 005 Task 3: ingestion provenance events + source ingestion hash.

  * sources.ingested_sha256: sha256 of the raw payload of the last ACCEPTED
    ingestion (identical re-submissions are detected as no-ops).
  * ingestion_events: append-only provenance per ingestion attempt (accepted
    or quarantined) with content hash, parser kind, chunk/duplicate counts,
    quarantine reasons, operator and timestamp.

Revision ID: 0006_ingestion
Revises: 0005_lumibench
Create Date: 2026-11-29
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0006_ingestion"
down_revision = "0005_lumibench"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "sources",
        sa.Column("ingested_sha256", sa.String(64), nullable=False, server_default=""),
    )
    op.create_table(
        "ingestion_events",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column(
            "source_id",
            sa.String(64),
            sa.ForeignKey("sources.source_id"),
            nullable=False,
        ),
        sa.Column("content_version", sa.String(64), nullable=False),
        sa.Column("content_sha256", sa.String(64), nullable=False),
        sa.Column("parser_kind", sa.String(16), nullable=False),
        sa.Column("chunk_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column(
            "duplicate_chunk_count", sa.Integer(), nullable=False, server_default="0"
        ),
        sa.Column("quarantined", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("quarantine_reasons", sa.JSON(), nullable=True),
        sa.Column("ingested_by", sa.String(255), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_ingestion_source", "ingestion_events", ["source_id", "created_at"]
    )


def downgrade() -> None:
    op.drop_index("ix_ingestion_source", table_name="ingestion_events")
    op.drop_table("ingestion_events")
    op.drop_column("sources", "ingested_sha256")
