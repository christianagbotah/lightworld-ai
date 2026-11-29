"""DIRECTIVE 006 schema: credential-epoch revocation, payment ledger,
documents, language preferences.

0008_d006_release.py

Adds:
  * users.credentials_updated_at / users.credentials_epoch (session
    revocation via embedded token epoch);
  * subscriptions.entitlement_activated_at (settlement-gated activation);
  * payment_transactions (full lifecycle ledger, tenant-scoped idempotency);
  * documents (tenant-isolated document intelligence records);
  * messages.language (multilingual auditing);
  * user_language_preferences (per-user language preferences).

Revision ID: 0008_d006
Revises: 0007_commerce
"""

import sqlalchemy as sa
from alembic import op

revision = "0008_d006"
down_revision = "0007_commerce"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Session revocation (DIRECTIVE 006 Task 1).
    op.add_column(
        "users",
        sa.Column("credentials_updated_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "users",
        sa.Column(
            "credentials_epoch", sa.Integer(), nullable=False, server_default="0"
        ),
    )

    # Settlement-gated entitlement activation (DIRECTIVE 006 Task 1).
    op.add_column(
        "subscriptions",
        sa.Column(
            "entitlement_activated_at", sa.DateTime(timezone=True), nullable=True
        ),
    )

    # Payment transaction lifecycle ledger (DIRECTIVE 006 Task 1).
    op.create_table(
        "payment_transactions",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "tenant_id",
            sa.String(36),
            sa.ForeignKey("tenants.id"),
            nullable=False,
        ),
        sa.Column(
            "subscription_id",
            sa.String(36),
            sa.ForeignKey("subscriptions.id"),
            nullable=True,
        ),
        sa.Column("plan_code", sa.String(32), nullable=False),
        sa.Column("provider", sa.String(32), nullable=False),
        sa.Column("reference", sa.String(255), nullable=False),
        sa.Column("idempotency_key", sa.String(128), nullable=True),
        sa.Column("amount_ghs", sa.Float(), nullable=False, server_default="0"),
        sa.Column("currency", sa.String(8), nullable=False, server_default="GHS"),
        sa.Column("status", sa.String(16), nullable=False, server_default="pending"),
        sa.Column(
            "settlement_verified",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
        sa.Column("settlement_channel", sa.String(32), nullable=False, server_default=""),
        sa.Column("settlement_evidence", sa.JSON(), nullable=False),
        sa.Column("status_history", sa.JSON(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("settled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_paytxn_tenant", "payment_transactions", ["tenant_id", "status"]
    )
    op.create_index(
        "ix_paytxn_provider_ref", "payment_transactions", ["provider", "reference"]
    )
    op.create_index(
        "uq_paytxn_tenant_idempotency",
        "payment_transactions",
        ["tenant_id", "idempotency_key"],
        unique=True,
    )
    op.create_index(
        "ix_payment_transactions_reference",
        "payment_transactions",
        ["reference"],
        unique=True,
    )
    op.create_index(
        "ix_payment_transactions_status", "payment_transactions", ["status"]
    )

    # Document intelligence records (DIRECTIVE 006 Task 2).
    op.create_table(
        "documents",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "tenant_id",
            sa.String(36),
            sa.ForeignKey("tenants.id"),
            nullable=False,
        ),
        sa.Column(
            "uploader_id", sa.String(36), sa.ForeignKey("users.id"), nullable=False
        ),
        sa.Column("filename", sa.String(255), nullable=False),
        sa.Column("declared_extension", sa.String(16), nullable=False),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="ready"),
        sa.Column("quarantine_reason", sa.String(512), nullable=False, server_default=""),
        sa.Column(
            "scan_performed",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
        sa.Column("scan_clean", sa.Boolean(), nullable=True),
        sa.Column("scan_detail", sa.String(512), nullable=False, server_default=""),
        sa.Column("parser_kind", sa.String(64), nullable=False, server_default=""),
        sa.Column("parse_notes", sa.JSON(), nullable=False),
        sa.Column("extracted_chars", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("injection_findings", sa.JSON(), nullable=False),
        sa.Column("protected_text", sa.Text(), nullable=False),
        sa.Column("provenance", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_documents_tenant", "documents", ["tenant_id", "created_at"])
    op.create_index("ix_documents_sha256", "documents", ["sha256"])

    # Multilingual auditing (DIRECTIVE 006 Task 5).
    op.add_column("messages", sa.Column("language", sa.String(16), nullable=True))

    # Language preferences (DIRECTIVE 006 Task 5).
    op.create_table(
        "user_language_preferences",
        sa.Column(
            "user_id", sa.String(36), sa.ForeignKey("users.id"), primary_key=True
        ),
        sa.Column(
            "tenant_id",
            sa.String(36),
            sa.ForeignKey("tenants.id"),
            nullable=False,
        ),
        sa.Column("primary_language", sa.String(16), nullable=False),
        sa.Column("fallback_language", sa.String(16), nullable=False, server_default="en"),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_user_language_preferences_tenant",
        "user_language_preferences",
        ["tenant_id"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_user_language_preferences_tenant", table_name="user_language_preferences"
    )
    op.drop_table("user_language_preferences")
    op.drop_column("messages", "language")
    op.drop_index("ix_documents_sha256", table_name="documents")
    op.drop_index("ix_documents_tenant", table_name="documents")
    op.drop_table("documents")
    op.drop_index("ix_payment_transactions_status", table_name="payment_transactions")
    op.drop_index(
        "ix_payment_transactions_reference", table_name="payment_transactions"
    )
    op.drop_index(
        "uq_paytxn_tenant_idempotency", table_name="payment_transactions"
    )
    op.drop_index("ix_paytxn_provider_ref", table_name="payment_transactions")
    op.drop_index("ix_paytxn_tenant", table_name="payment_transactions")
    op.drop_table("payment_transactions")
    op.drop_column("subscriptions", "entitlement_activated_at")
    op.drop_column("users", "credentials_epoch")
    op.drop_column("users", "credentials_updated_at")
