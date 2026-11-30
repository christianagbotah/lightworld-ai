"""DIRECTIVE 010 Task 6: user feedback + incident reporting.

Revision ID: 0018_d010_feedback
Revises: 0017_hubtel_readiness
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0018_d010_feedback"
down_revision = "0017_hubtel_readiness"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "user_feedback",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "tenant_id",
            sa.String(36),
            sa.ForeignKey("tenants.id"),
            nullable=False,
        ),
        sa.Column(
            "user_id",
            sa.String(36),
            sa.ForeignKey("users.id"),
            nullable=False,
        ),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("category", sa.String(32), nullable=False),
        sa.Column("severity", sa.String(16), nullable=False),
        sa.Column("message", sa.String(4000), nullable=False),
        sa.Column("session_id", sa.String(36), nullable=True),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("admin_response", sa.String(2000), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
    )
    op.create_index(
        "ix_user_feedback_tenant", "user_feedback", ["tenant_id"]
    )
    op.create_index("ix_user_feedback_user", "user_feedback", ["user_id"])
    op.create_index(
        "ix_user_feedback_status", "user_feedback", ["status"]
    )


def downgrade() -> None:
    op.drop_index("ix_user_feedback_status", table_name="user_feedback")
    op.drop_index("ix_user_feedback_user", table_name="user_feedback")
    op.drop_index("ix_user_feedback_tenant", table_name="user_feedback")
    op.drop_table("user_feedback")
