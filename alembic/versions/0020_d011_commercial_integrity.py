"""DIRECTIVE 011 Task 1: commercial integrity hardening.

Fixed-precision monetary fields (Float -> Numeric(12,2)), exact
payment-intent-to-invoice binding column, duplicate subscription-period
backstop (btree_gist exclusion constraint over live invoice periods),
and the refund + credit-note ledgers.

Revision ID: 0020_d011_commercial_integrity
Revises: 0019_d010_commercial
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0020_d011_commercial_integrity"
down_revision = "0019_d010_commercial"
branch_labels = None
depends_on = None

# (table, column, original server default literal or None)
_MONEY_COLUMNS: list[tuple[str, str, str | None]] = [
    ("invoices", "subtotal_ghs", None),
    ("invoices", "tax_ghs", None),
    ("invoices", "total_ghs", None),
    ("invoice_lines", "unit_price_ghs", None),
    ("invoice_lines", "amount_ghs", None),
    # migration 0008 created this column WITH server_default="0"
    ("payment_transactions", "amount_ghs", "0"),
]


def upgrade() -> None:
    # --- fixed-precision monetary fields (pesewa-exact storage) --------
    for table, column, _default in _MONEY_COLUMNS:
        op.alter_column(
            table,
            column,
            existing_type=sa.Float(),
            type_=sa.Numeric(12, 2),
            existing_nullable=False,
            postgresql_using=f"{column}::numeric(12,2)",
        )

    # --- exact payment-intent-to-invoice binding ------------------------
    op.add_column(
        "payment_transactions",
        sa.Column("bound_invoice_id", sa.String(36), nullable=True),
    )
    op.create_foreign_key(
        "fk_paytxn_bound_invoice",
        "payment_transactions",
        "invoices",
        ["bound_invoice_id"],
        ["id"],
    )
    op.create_index(
        "ix_paytxn_bound_invoice", "payment_transactions", ["bound_invoice_id"]
    )

    # --- duplicate subscription-period backstop (PostgreSQL) ------------
    # The overlap exclusion constraint is the durable SQL-level guard: for
    # one tenant, no two LIVE (non-void) invoices may cover overlapping
    # periods (half-open intervals; boundary-touching periods remain
    # legal). btree_gist is required for the scalar equality member.
    #
    # PORTABILITY (fail-visible, never fail-silent): some PostgreSQL
    # builds (e.g. embedded/pgserver wheels) ship without the contrib
    # btree_gist extension. The migration ATTEMPTS the extension and, if
    # unavailable, degrades EXPLICITLY with a NOTICE: the service-layer
    # overlap guard and the exact-duplicate partial unique index remain
    # active, while the non-identical-overlap race backstop is disabled
    # until the operator provisions btree_gist and re-runs the migration
    # (downgrade + upgrade re-attempts it). Hosted CI and staging use
    # PostgreSQL images WITH contrib, where the constraint is always on.
    op.execute(
        "DO $$ BEGIN "
        "CREATE EXTENSION IF NOT EXISTS btree_gist; "
        "EXCEPTION WHEN undefined_file OR feature_not_supported THEN "
        "RAISE NOTICE 'btree_gist unavailable: the overlapping-period "
        "exclusion backstop is DISABLED on this PostgreSQL build "
        "(service-layer duplicate-period guard and the exact-duplicate "
        "partial unique index remain active)'; "
        "END $$;"
    )
    op.execute(
        "DO $$ BEGIN "
        "IF EXISTS (SELECT 1 FROM pg_extension WHERE extname = 'btree_gist') "
        "AND NOT EXISTS ("
        "  SELECT 1 FROM pg_constraint WHERE conname = "
        "  'excl_invoices_tenant_live_period') THEN "
        "ALTER TABLE invoices ADD CONSTRAINT excl_invoices_tenant_live_period "
        "EXCLUDE USING gist ("
        "tenant_id WITH =, "
        "tstzrange(period_start, period_end, '[)') WITH &&"
        ") WHERE (status <> 'void'); "
        "END IF; "
        "END $$;"
    )

    # --- refund ledger ---------------------------------------------------
    op.create_table(
        "invoice_refunds",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "invoice_id",
            sa.String(36),
            sa.ForeignKey("invoices.id"),
            nullable=False,
        ),
        sa.Column(
            "tenant_id",
            sa.String(36),
            sa.ForeignKey("tenants.id"),
            nullable=False,
        ),
        sa.Column(
            "payment_transaction_id",
            sa.String(36),
            sa.ForeignKey("payment_transactions.id"),
            nullable=True,
        ),
        sa.Column("amount_ghs", sa.Numeric(12, 2), nullable=False),
        sa.Column("currency", sa.String(8), nullable=False),
        sa.Column("reason", sa.String(500), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("settlement_evidence", sa.JSON(), nullable=False),
        sa.Column("processed_at", sa.DateTime(timezone=True), nullable=True),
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
        "ix_invoice_refunds_invoice", "invoice_refunds", ["invoice_id", "status"]
    )
    op.create_index("ix_invoice_refunds_tenant", "invoice_refunds", ["tenant_id"])

    # --- credit-note ledger ----------------------------------------------
    op.create_table(
        "credit_notes",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "tenant_id",
            sa.String(36),
            sa.ForeignKey("tenants.id"),
            nullable=False,
        ),
        sa.Column("credit_number", sa.String(32), nullable=False, unique=True),
        sa.Column("amount_ghs", sa.Numeric(12, 2), nullable=False),
        sa.Column("currency", sa.String(8), nullable=False),
        sa.Column("reason", sa.String(500), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column(
            "applied_invoice_id",
            sa.String(36),
            sa.ForeignKey("invoices.id"),
            nullable=True,
        ),
        sa.Column("applied_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("voided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("void_reason", sa.String(500), nullable=False),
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
    op.create_index("ix_credit_notes_tenant", "credit_notes", ["tenant_id", "status"])


def downgrade() -> None:
    op.drop_index("ix_credit_notes_tenant", table_name="credit_notes")
    op.drop_table("credit_notes")
    op.drop_index("ix_invoice_refunds_tenant", table_name="invoice_refunds")
    op.drop_index("ix_invoice_refunds_invoice", table_name="invoice_refunds")
    op.drop_table("invoice_refunds")
    op.execute(
        "ALTER TABLE invoices DROP CONSTRAINT IF EXISTS excl_invoices_tenant_live_period"
    )
    op.drop_index("ix_paytxn_bound_invoice", table_name="payment_transactions")
    op.drop_constraint(
        "fk_paytxn_bound_invoice", "payment_transactions", type_="foreignkey"
    )
    op.drop_column("payment_transactions", "bound_invoice_id")
    for table, column, default in _MONEY_COLUMNS:
        kwargs: dict[str, object] = {
            "existing_type": sa.Numeric(12, 2),
            "type_": sa.Float(),
            "existing_nullable": False,
            "postgresql_using": f"{column}::double precision",
        }
        if default is not None:
            kwargs["server_default"] = sa.text(f"'{default}'::double precision")
        op.alter_column(table, column, **kwargs)
