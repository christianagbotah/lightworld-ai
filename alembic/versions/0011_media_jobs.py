"""DIRECTIVE 007 schema: media job tracking and assets (Studio/Voice/Vision).

0011_media_jobs.py

Adds:
  * media_jobs (job lifecycle: queued/running/succeeded/failed/cancelled,
    progress, cancellation, provenance-capable params);
  * media_assets (produced assets with tenant-isolated storage keys and
    full provenance).

Revision ID: 0011_media
Revises: 0010_research
"""

import sqlalchemy as sa
from alembic import op

revision = "0011_media"
down_revision = "0010_research"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "media_jobs",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "tenant_id",
            sa.String(36),
            sa.ForeignKey("tenants.id"),
            nullable=False,
        ),
        sa.Column(
            "user_id", sa.String(36), sa.ForeignKey("users.id"), nullable=False
        ),
        sa.Column("capability", sa.String(40), nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="queued"),
        sa.Column("progress", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("params", sa.JSON(), nullable=False),
        sa.Column("provider", sa.String(64), nullable=False, server_default=""),
        sa.Column("error", sa.String(512), nullable=False, server_default=""),
        sa.Column(
            "cancel_requested",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_media_jobs_tenant", "media_jobs", ["tenant_id", "created_at"])

    op.create_table(
        "media_assets",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "tenant_id",
            sa.String(36),
            sa.ForeignKey("tenants.id"),
            nullable=False,
        ),
        sa.Column(
            "job_id",
            sa.String(36),
            sa.ForeignKey("media_jobs.id"),
            nullable=True,
        ),
        sa.Column("capability", sa.String(40), nullable=False),
        sa.Column("filename", sa.String(255), nullable=False),
        sa.Column("media_type", sa.String(64), nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.Column("provenance", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_media_assets_tenant", "media_assets", ["tenant_id"])
    op.create_index("ix_media_assets_sha256", "media_assets", ["sha256"])


def downgrade() -> None:
    op.drop_index("ix_media_assets_sha256", table_name="media_assets")
    op.drop_index("ix_media_assets_tenant", table_name="media_assets")
    op.drop_table("media_assets")
    op.drop_index("ix_media_jobs_tenant", table_name="media_jobs")
    op.drop_table("media_jobs")
