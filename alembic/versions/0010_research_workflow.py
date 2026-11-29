"""DIRECTIVE 007 schema: Lumi Research workflow sessions.

0010_research_workflow.py

Adds:
  * research_sessions (tenant-scoped research workflow sessions);
  * research_collections (named evidence collections);
  * research_sources (discovered/recorded sources with credibility and
    freshness metadata);
  * research_citations (deterministically formatted citations);
  * research_reports (assembled evidence inventory + operator text).

Revision ID: 0010_research
Revises: 0009_lumi_code
"""

import sqlalchemy as sa
from alembic import op

revision = "0010_research"
down_revision = "0009_lumi_code"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "research_sessions",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "tenant_id",
            sa.String(36),
            sa.ForeignKey("tenants.id"),
            nullable=False,
        ),
        sa.Column(
            "owner_id", sa.String(36), sa.ForeignKey("users.id"), nullable=False
        ),
        sa.Column("title", sa.String(255), nullable=False),
        sa.Column("topic", sa.String(512), nullable=False, server_default=""),
        sa.Column("status", sa.String(16), nullable=False, server_default="active"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_rsessions_tenant", "research_sessions", ["tenant_id", "created_at"]
    )

    op.create_table(
        "research_collections",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "tenant_id",
            sa.String(36),
            sa.ForeignKey("tenants.id"),
            nullable=False,
        ),
        sa.Column(
            "session_id",
            sa.String(36),
            sa.ForeignKey("research_sessions.id"),
            nullable=False,
        ),
        sa.Column("title", sa.String(255), nullable=False),
        sa.Column("description", sa.String(512), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_rcollections_tenant", "research_collections", ["tenant_id"])

    op.create_table(
        "research_sources",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "tenant_id",
            sa.String(36),
            sa.ForeignKey("tenants.id"),
            nullable=False,
        ),
        sa.Column(
            "session_id",
            sa.String(36),
            sa.ForeignKey("research_sessions.id"),
            nullable=False,
        ),
        sa.Column(
            "collection_id",
            sa.String(36),
            sa.ForeignKey("research_collections.id"),
            nullable=True,
        ),
        sa.Column("url", sa.String(1024), nullable=False, server_default=""),
        sa.Column("title", sa.String(255), nullable=False),
        sa.Column("publisher", sa.String(255), nullable=False, server_default=""),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("retrieved_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("source_type", sa.String(24), nullable=False, server_default="web"),
        sa.Column(
            "credibility_tier", sa.String(16), nullable=False, server_default="unverified"
        ),
        sa.Column(
            "credibility_verified",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
        sa.Column(
            "credibility_notes", sa.String(512), nullable=False, server_default=""
        ),
        sa.Column(
            "license_reference", sa.String(255), nullable=False, server_default=""
        ),
        sa.Column(
            "discovery_adapter", sa.String(64), nullable=False, server_default="manual"
        ),
        sa.Column("metadata", sa.JSON(), nullable=False),
    )
    op.create_index("ix_rsources_tenant", "research_sources", ["tenant_id"])
    op.create_index("ix_rsources_session", "research_sources", ["session_id"])

    op.create_table(
        "research_citations",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "tenant_id",
            sa.String(36),
            sa.ForeignKey("tenants.id"),
            nullable=False,
        ),
        sa.Column(
            "session_id",
            sa.String(36),
            sa.ForeignKey("research_sessions.id"),
            nullable=False,
        ),
        sa.Column(
            "source_id",
            sa.String(36),
            sa.ForeignKey("research_sources.id"),
            nullable=False,
        ),
        sa.Column("citation_key", sa.String(32), nullable=False),
        sa.Column("style", sa.String(24), nullable=False, server_default="apa-like-v1"),
        sa.Column("formatted", sa.String(1024), nullable=False),
        sa.Column("excerpt", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_rcitations_session", "research_citations", ["session_id"])

    op.create_table(
        "research_reports",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "tenant_id",
            sa.String(36),
            sa.ForeignKey("tenants.id"),
            nullable=False,
        ),
        sa.Column(
            "session_id",
            sa.String(36),
            sa.ForeignKey("research_sessions.id"),
            nullable=False,
        ),
        sa.Column("title", sa.String(255), nullable=False),
        sa.Column("sections", sa.JSON(), nullable=False),
        sa.Column("evidence_summary", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_rreports_session", "research_reports", ["session_id"])


def downgrade() -> None:
    op.drop_index("ix_rreports_session", table_name="research_reports")
    op.drop_table("research_reports")
    op.drop_index("ix_rcitations_session", table_name="research_citations")
    op.drop_table("research_citations")
    op.drop_index("ix_rsources_session", table_name="research_sources")
    op.drop_index("ix_rsources_tenant", table_name="research_sources")
    op.drop_table("research_sources")
    op.drop_index("ix_rcollections_tenant", table_name="research_collections")
    op.drop_table("research_collections")
    op.drop_index("ix_rsessions_tenant", table_name="research_sessions")
    op.drop_table("research_sessions")
