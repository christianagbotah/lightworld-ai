"""DIRECTIVE 007 schema: Lumi Code multi-file projects.

0009_lumi_code.py

Adds:
  * code_projects (tenant-scoped multi-file coding workspace projects);
  * code_files (per-project versioned files, unique by path);
  * code_file_revisions (bounded per-file revision history for diffs).

Revision ID: 0009_lumi_code
Revises: 0008_d006
"""

import sqlalchemy as sa
from alembic import op

revision = "0009_lumi_code"
down_revision = "0008_d006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "code_projects",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "tenant_id",
            sa.String(36),
            sa.ForeignKey("tenants.id"),
            nullable=False,
        ),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("description", sa.String(512), nullable=False, server_default=""),
        sa.Column("primary_language", sa.String(32), nullable=False, server_default=""),
        sa.Column(
            "created_by", sa.String(36), sa.ForeignKey("users.id"), nullable=False
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_code_projects_tenant", "code_projects", ["tenant_id", "created_at"]
    )
    op.create_index(
        "uq_code_projects_tenant_name",
        "code_projects",
        ["tenant_id", "name"],
        unique=True,
    )

    op.create_table(
        "code_files",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "project_id",
            sa.String(36),
            sa.ForeignKey("code_projects.id"),
            nullable=False,
        ),
        sa.Column(
            "tenant_id",
            sa.String(36),
            sa.ForeignKey("tenants.id"),
            nullable=False,
        ),
        sa.Column("path", sa.String(255), nullable=False),
        sa.Column("language", sa.String(32), nullable=False, server_default=""),
        sa.Column("revision", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("size_bytes", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_code_files_tenant", "code_files", ["tenant_id"])
    op.create_index(
        "uq_code_files_project_path", "code_files", ["project_id", "path"], unique=True
    )

    op.create_table(
        "code_file_revisions",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column(
            "file_id",
            sa.String(36),
            sa.ForeignKey("code_files.id"),
            nullable=False,
        ),
        sa.Column(
            "tenant_id",
            sa.String(36),
            sa.ForeignKey("tenants.id"),
            nullable=False,
        ),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_code_revs_file", "code_file_revisions", ["file_id", "revision"]
    )


def downgrade() -> None:
    op.drop_index("ix_code_revs_file", table_name="code_file_revisions")
    op.drop_table("code_file_revisions")
    op.drop_index("uq_code_files_project_path", table_name="code_files")
    op.drop_index("ix_code_files_tenant", table_name="code_files")
    op.drop_table("code_files")
    op.drop_index("uq_code_projects_tenant_name", table_name="code_projects")
    op.drop_index("ix_code_projects_tenant", table_name="code_projects")
    op.drop_table("code_projects")
