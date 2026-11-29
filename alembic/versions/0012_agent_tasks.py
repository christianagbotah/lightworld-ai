"""DIRECTIVE 007 schema: agent orchestration foundation.

0012_agent_tasks.py

Adds:
  * agent_tasks (plan + lifecycle status + budgets);
  * agent_steps (per-step state, results, validation records);
  * agent_approvals (human approval with separation of duties).

Revision ID: 0012_agents
Revises: 0011_media
"""

import sqlalchemy as sa
from alembic import op

revision = "0012_agents"
down_revision = "0011_media"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "agent_tasks",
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
        sa.Column("title", sa.String(255), nullable=False),
        sa.Column("status", sa.String(24), nullable=False, server_default="planning"),
        sa.Column("current_step", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("budget", sa.JSON(), nullable=False),
        sa.Column("error", sa.String(512), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_agent_tasks_tenant", "agent_tasks", ["tenant_id", "created_at"])

    op.create_table(
        "agent_steps",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column(
            "task_id",
            sa.String(36),
            sa.ForeignKey("agent_tasks.id"),
            nullable=False,
        ),
        sa.Column(
            "tenant_id",
            sa.String(36),
            sa.ForeignKey("tenants.id"),
            nullable=False,
        ),
        sa.Column("ordinal", sa.Integer(), nullable=False),
        sa.Column("tool", sa.String(64), nullable=False),
        sa.Column("params", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(24), nullable=False, server_default="pending"),
        sa.Column("result", sa.JSON(), nullable=False),
        sa.Column("validation", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_agent_steps_task", "agent_steps", ["task_id", "ordinal"])

    op.create_table(
        "agent_approvals",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "tenant_id",
            sa.String(36),
            sa.ForeignKey("tenants.id"),
            nullable=False,
        ),
        sa.Column(
            "task_id",
            sa.String(36),
            sa.ForeignKey("agent_tasks.id"),
            nullable=False,
        ),
        sa.Column(
            "step_id", sa.Integer(), sa.ForeignKey("agent_steps.id"), nullable=False
        ),
        sa.Column("requested_by", sa.String(36), nullable=False),
        sa.Column("granted_by", sa.String(36), nullable=False, server_default=""),
        sa.Column(
            "granted", sa.Boolean(), nullable=False, server_default=sa.text("false")
        ),
        sa.Column("scope", sa.String(255), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("granted_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_agent_approvals_task", "agent_approvals", ["task_id"])


def downgrade() -> None:
    op.drop_index("ix_agent_approvals_task", table_name="agent_approvals")
    op.drop_table("agent_approvals")
    op.drop_index("ix_agent_steps_task", table_name="agent_steps")
    op.drop_table("agent_steps")
    op.drop_index("ix_agent_tasks_tenant", table_name="agent_tasks")
    op.drop_table("agent_tasks")
