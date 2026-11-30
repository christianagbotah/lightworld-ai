"""DIRECTIVE 009 Task 6: Hubtel production contract-verification reviews.

hubtel_readiness_reviews: append-only commercial-readiness review
decisions. Production paid checkouts are gated on the LATEST decision
being an approval; a later refusal re-closes payments immediately.
With no review recorded the gate stays closed - production payments
are never enabled by default.

Revision ID: 0017_hubtel_readiness
Revises: 0016_benchmark_mgmt
Create Date: 2026-11-30
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0017_hubtel_readiness"
down_revision = "0016_benchmark_mgmt"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "hubtel_readiness_reviews",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("contract_reference", sa.String(255), nullable=False),
        sa.Column("decision", sa.String(16), nullable=False),
        sa.Column(
            "merchant_account_verified",
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        ),
        sa.Column(
            "settlement_account_verified",
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        ),
        sa.Column(
            "webhook_secret_configured",
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        ),
        sa.Column(
            "webhook_signature_verified",
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        ),
        sa.Column(
            "rates_and_fees_reviewed",
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        ),
        sa.Column(
            "support_and_dispute_contacts_confirmed",
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        ),
        sa.Column(
            "data_processing_terms_reviewed",
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        ),
        sa.Column("reviewed_by", sa.String(255), nullable=False, server_default=""),
        sa.Column("notes", sa.String(1024), nullable=False, server_default=""),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
    )


def downgrade() -> None:
    op.drop_table("hubtel_readiness_reviews")
