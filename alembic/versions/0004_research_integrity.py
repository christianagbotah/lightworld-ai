"""P1-A research integrity columns.

  * datasets.synthetic distinguishes synthetic development datasets from
    verified datasets (synthetic results can never support production
    promotion).
  * model_registry.version + artifact_sha256 are the immutable model
    binding recorded on every evaluation run.
  * eval_runs gain the full binding columns: model id/version/artifact hash,
    dataset id/version/hash, benchmark version and execution config.
  * promotion_decisions.stage separates research approval from production
    promotion.

Revision ID: 0004_research_integrity
Revises: 0003_research
Create Date: 2026-11-29
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0004_research_integrity"
down_revision = "0003_research"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "datasets",
        sa.Column("synthetic", sa.Boolean(), nullable=False, server_default=sa.true()),
    )
    op.add_column(
        "model_registry",
        sa.Column("version", sa.String(64), nullable=False, server_default="v1"),
    )
    op.add_column(
        "model_registry",
        sa.Column("artifact_sha256", sa.String(64), nullable=False, server_default=""),
    )
    op.add_column(
        "eval_runs",
        sa.Column("benchmark_version", sa.String(64), nullable=False, server_default=""),
    )
    op.add_column(
        "eval_runs", sa.Column("model_id", sa.String(64), nullable=False, server_default="")
    )
    op.add_column(
        "eval_runs",
        sa.Column("model_version", sa.String(64), nullable=False, server_default=""),
    )
    op.add_column(
        "eval_runs",
        sa.Column(
            "model_artifact_sha256", sa.String(64), nullable=False, server_default=""
        ),
    )
    op.add_column(
        "eval_runs", sa.Column("dataset_id", sa.String(64), nullable=False, server_default="")
    )
    op.add_column(
        "eval_runs",
        sa.Column("dataset_version", sa.String(64), nullable=False, server_default=""),
    )
    op.add_column(
        "eval_runs",
        sa.Column("dataset_sha256", sa.String(64), nullable=False, server_default=""),
    )
    op.add_column("eval_runs", sa.Column("execution_config", sa.JSON(), nullable=True))
    op.add_column(
        "promotion_decisions",
        sa.Column("stage", sa.String(16), nullable=False, server_default="research"),
    )


def downgrade() -> None:
    op.drop_column("promotion_decisions", "stage")
    op.drop_column("eval_runs", "execution_config")
    op.drop_column("eval_runs", "dataset_sha256")
    op.drop_column("eval_runs", "dataset_version")
    op.drop_column("eval_runs", "dataset_id")
    op.drop_column("eval_runs", "model_artifact_sha256")
    op.drop_column("eval_runs", "model_version")
    op.drop_column("eval_runs", "model_id")
    op.drop_column("eval_runs", "benchmark_version")
    op.drop_column("model_registry", "artifact_sha256")
    op.drop_column("model_registry", "version")
    op.drop_column("datasets", "synthetic")
