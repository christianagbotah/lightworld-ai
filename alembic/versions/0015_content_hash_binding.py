"""DIRECTIVE 009 correction: bind content approvals to immutable hashes.

knowledge_content_reviews.content_sha256: every human content review
records the IMMUTABLE sha256 of the reviewed snapshot alongside the
content version. Serving compares BOTH the version AND the hash against
the source's current ingested content - a review recorded against
different content never authorizes serving (fail-closed). Legacy rows
default to the empty string, which only serves content that was never
ingested (real sources must be re-reviewed to regain serving).

Revision ID: 0015_content_hash_binding
Revises: 0014_d009_knowledge
Create Date: 2026-11-30
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0015_content_hash_binding"
down_revision = "0014_d009_knowledge"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "knowledge_content_reviews",
        sa.Column("content_sha256", sa.String(64), nullable=False, server_default=""),
    )


def downgrade() -> None:
    op.drop_column("knowledge_content_reviews", "content_sha256")
