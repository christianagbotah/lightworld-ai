"""DIRECTIVE 011 Task 5: beta participation revocation column.

``beta_participations.revoked_at`` records WHEN an administrator revoked a
participant's admission. The application-level beta access gate
(``lightworld_ai.billing.beta_access``, mounted when
``LIGHTWORLD_BETA_ACCESS_ENFORCEMENT=enforced``) refuses any user whose
participation status is ``revoked``; the column is the audit timestamp of
that transition (the status string itself already existed).

Revision ID: 0021_d011_beta_access
Revises: 0020_d011_commercial_integrity
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0021_d011_beta_access"
down_revision = "0020_d011_commercial_integrity"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "beta_participations",
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("beta_participations", "revoked_at")
