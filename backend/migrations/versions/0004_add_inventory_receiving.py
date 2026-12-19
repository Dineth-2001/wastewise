"""add_inventory_receiving

Revision ID: 0004
Revises: 0003
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0004"
down_revision: str | Sequence[str] | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_unique_constraint(
        "uq_purchase_order_items_receiving_scope",
        "purchase_order_items",
        ["organization_id", "store_id", "purchase_order_id", "store_product_id", "id"],
    )
    op.create_table(
        "inventory_receipts",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("store_id", sa.Uuid(), nullable=False),
        sa.Column("purchase_order_id", sa.Uuid(), nullable=False),
        sa.Column("supplier_id", sa.Uuid(), nullable=False),
        sa.Column("received_by", sa.Uuid(), nullable=False),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("delivery_reference", sa.String(length=100), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("order_status_after", sa.String(length=24), nullable=False),
        sa.Column("idempotency_key", sa.String(length=128, collation="C"), nullable=False),
        sa.Column("request_fingerprint", sa.LargeBinary(), nullable=False),
        sa.Column(
            "fingerprint_version", sa.SmallInteger(), server_default=sa.text("1"), nullable=False
        ),
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "delivery_reference IS NULL OR "
            "(delivery_reference = btrim(delivery_reference) AND delivery_reference <> '')",
            name=op.f("ck_inventory_receipts_reference"),
        ),
        sa.CheckConstraint(
            "idempotency_key ~ '^[A-Za-z0-9._~-]{1,128}$'",
            name=op.f("ck_inventory_receipts_idempotency_key"),
        ),
        sa.CheckConstraint(
            "order_status_after IN ('partially_received', 'received')",
            name=op.f("ck_inventory_receipts_order_status_after"),
        ),
        sa.CheckConstraint("isfinite(received_at)", name=op.f("ck_inventory_receipts_received_at")),
        sa.CheckConstraint(
            "notes IS NULL OR (notes = btrim(notes) AND length(notes) BETWEEN 1 AND 2000)",
            name=op.f("ck_inventory_receipts_notes"),
        ),
        sa.CheckConstraint(
            "octet_length(request_fingerprint) = 32 AND fingerprint_version > 0",
            name=op.f("ck_inventory_receipts_fingerprint"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "store_id", "supplier_id", "purchase_order_id"],
            [
                "purchase_orders.organization_id",
                "purchase_orders.store_id",
                "purchase_orders.supplier_id",
                "purchase_orders.id",
            ],
            name="fk_inventory_receipts_order",
            onupdate="RESTRICT",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["received_by"],
            ["users.id"],
            name="fk_inventory_receipts_actor",
            onupdate="RESTRICT",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_inventory_receipts")),
        sa.UniqueConstraint(
            "organization_id",
            "store_id",
            "purchase_order_id",
            "id",
            name="uq_inventory_receipts_scope",
        ),
        sa.UniqueConstraint(
            "organization_id",
            "store_id",
            "received_by",
            "idempotency_key",
            name="uq_inventory_receipts_idempotency",
        ),
    )
    op.create_index(
        "ix_inventory_receipts_actor", "inventory_receipts", ["received_by"], unique=False
    )
    op.create_index(
        "ix_inventory_receipts_scope_order",
        "inventory_receipts",
        ["organization_id", "store_id", "purchase_order_id", "received_at", "id"],
        unique=False,
    )
    op.create_index(
        "ix_inventory_receipts_scope_received",
        "inventory_receipts",
        ["organization_id", "store_id", "received_at", "id"],
        unique=False,
    )
    op.create_table(
        "inventory_batches",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("store_id", sa.Uuid(), nullable=False),
        sa.Column("store_product_id", sa.Uuid(), nullable=False),
        sa.Column("purchase_order_id", sa.Uuid(), nullable=False),
        sa.Column("purchase_order_item_id", sa.Uuid(), nullable=False),
        sa.Column("receipt_id", sa.Uuid(), nullable=False),
        sa.Column("batch_number", sa.String(length=100), nullable=False),
        sa.Column("initial_quantity", sa.Numeric(precision=14, scale=3), nullable=False),
        sa.Column("current_quantity", sa.Numeric(precision=14, scale=3), nullable=False),
        sa.Column("unit_cost", sa.Numeric(precision=14, scale=4), nullable=False),
        sa.Column("manufactured_date", sa.Date(), nullable=True),
        sa.Column("expiry_date", sa.Date(), nullable=True),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "status", sa.String(length=24), server_default=sa.text("'available'"), nullable=False
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "batch_number = btrim(batch_number) AND batch_number <> ''",
            name=op.f("ck_inventory_batches_number"),
        ),
        sa.CheckConstraint(
            "current_quantity >= 0 AND current_quantity < 'Infinity'::numeric",
            name=op.f("ck_inventory_batches_current_qty"),
        ),
        sa.CheckConstraint(
            "initial_quantity > 0 AND initial_quantity < 'Infinity'::numeric",
            name=op.f("ck_inventory_batches_initial_qty"),
        ),
        sa.CheckConstraint(
            "status <> 'closed' OR current_quantity = 0",
            name=op.f("ck_inventory_batches_closed_empty"),
        ),
        sa.CheckConstraint(
            "status IN ('available', 'quarantined', 'closed')",
            name=op.f("ck_inventory_batches_status"),
        ),
        sa.CheckConstraint(
            "unit_cost >= 0 AND unit_cost < 'Infinity'::numeric",
            name=op.f("ck_inventory_batches_cost"),
        ),
        sa.CheckConstraint(
            "(manufactured_date IS NULL OR isfinite(manufactured_date)) "
            "AND (expiry_date IS NULL OR isfinite(expiry_date)) "
            "AND (manufactured_date IS NULL OR expiry_date IS NULL "
            "OR expiry_date >= manufactured_date)",
            name=op.f("ck_inventory_batches_dates"),
        ),
        sa.CheckConstraint("isfinite(received_at)", name=op.f("ck_inventory_batches_received_at")),
        sa.ForeignKeyConstraint(
            ["organization_id", "store_id", "purchase_order_id", "receipt_id"],
            [
                "inventory_receipts.organization_id",
                "inventory_receipts.store_id",
                "inventory_receipts.purchase_order_id",
                "inventory_receipts.id",
            ],
            name="fk_inventory_batches_receipt",
            onupdate="RESTRICT",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            [
                "organization_id",
                "store_id",
                "purchase_order_id",
                "store_product_id",
                "purchase_order_item_id",
            ],
            [
                "purchase_order_items.organization_id",
                "purchase_order_items.store_id",
                "purchase_order_items.purchase_order_id",
                "purchase_order_items.store_product_id",
                "purchase_order_items.id",
            ],
            name="fk_inventory_batches_order_item",
            onupdate="RESTRICT",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_inventory_batches")),
        sa.UniqueConstraint("organization_id", "store_id", "id", name="uq_inventory_batches_scope"),
    )
    op.create_index(
        "ix_inventory_batches_positive_stock",
        "inventory_batches",
        ["organization_id", "store_id", "store_product_id"],
        unique=False,
        postgresql_where=sa.text("current_quantity > 0"),
    )
    op.create_index(
        "ix_inventory_batches_scope_expiry",
        "inventory_batches",
        ["organization_id", "store_id", "expiry_date", "id"],
        unique=False,
    )
    op.create_index(
        "ix_inventory_batches_scope_order_item",
        "inventory_batches",
        [
            "organization_id",
            "store_id",
            "purchase_order_id",
            "purchase_order_item_id",
            "store_product_id",
        ],
        unique=False,
    )
    op.create_index(
        "ix_inventory_batches_scope_receipt",
        "inventory_batches",
        ["organization_id", "store_id", "receipt_id", "received_at", "id"],
        unique=False,
    )
    op.create_index(
        "ix_inventory_batches_scope_received",
        "inventory_batches",
        ["organization_id", "store_id", "received_at", "id"],
        unique=False,
    )
    op.create_table(
        "inventory_movements",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("store_id", sa.Uuid(), nullable=False),
        sa.Column("batch_id", sa.Uuid(), nullable=False),
        sa.Column("movement_type", sa.String(length=24), nullable=False),
        sa.Column("quantity_delta", sa.Numeric(precision=14, scale=3), nullable=False),
        sa.Column("performed_by", sa.Uuid(), nullable=False),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("movement_type = 'RECEIVE'", name=op.f("ck_inventory_movements_type")),
        sa.CheckConstraint(
            "quantity_delta > 0 AND quantity_delta < 'Infinity'::numeric",
            name=op.f("ck_inventory_movements_delta"),
        ),
        sa.CheckConstraint(
            "isfinite(occurred_at)", name=op.f("ck_inventory_movements_occurred_at")
        ),
        sa.CheckConstraint(
            "notes IS NULL OR (notes = btrim(notes) AND length(notes) BETWEEN 1 AND 2000)",
            name=op.f("ck_inventory_movements_notes"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "store_id", "batch_id"],
            [
                "inventory_batches.organization_id",
                "inventory_batches.store_id",
                "inventory_batches.id",
            ],
            name="fk_inventory_movements_batch",
            onupdate="RESTRICT",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["performed_by"],
            ["users.id"],
            name="fk_inventory_movements_actor",
            onupdate="RESTRICT",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_inventory_movements")),
    )
    op.create_index(
        "ix_inventory_movements_actor", "inventory_movements", ["performed_by"], unique=False
    )
    op.create_index(
        "ix_inventory_movements_scope_batch",
        "inventory_movements",
        ["organization_id", "store_id", "batch_id", "occurred_at", "id"],
        unique=False,
    )
    op.create_index(
        "ix_inventory_movements_scope_time",
        "inventory_movements",
        ["organization_id", "store_id", "occurred_at", "id"],
        unique=False,
    )
    op.create_index(
        "uq_inventory_movements_receive_batch",
        "inventory_movements",
        ["batch_id"],
        unique=True,
        postgresql_where=sa.text("movement_type = 'RECEIVE'"),
    )


def downgrade() -> None:
    op.drop_index(
        "uq_inventory_movements_receive_batch",
        table_name="inventory_movements",
        postgresql_where=sa.text("movement_type = 'RECEIVE'"),
    )
    op.drop_index("ix_inventory_movements_scope_time", table_name="inventory_movements")
    op.drop_index("ix_inventory_movements_scope_batch", table_name="inventory_movements")
    op.drop_index("ix_inventory_movements_actor", table_name="inventory_movements")
    op.drop_table("inventory_movements")
    op.drop_index("ix_inventory_batches_scope_received", table_name="inventory_batches")
    op.drop_index("ix_inventory_batches_scope_receipt", table_name="inventory_batches")
    op.drop_index("ix_inventory_batches_scope_order_item", table_name="inventory_batches")
    op.drop_index("ix_inventory_batches_scope_expiry", table_name="inventory_batches")
    op.drop_index(
        "ix_inventory_batches_positive_stock",
        table_name="inventory_batches",
        postgresql_where=sa.text("current_quantity > 0"),
    )
    op.drop_table("inventory_batches")
    op.drop_index("ix_inventory_receipts_scope_received", table_name="inventory_receipts")
    op.drop_index("ix_inventory_receipts_scope_order", table_name="inventory_receipts")
    op.drop_index("ix_inventory_receipts_actor", table_name="inventory_receipts")
    op.drop_table("inventory_receipts")
    op.drop_constraint(
        "uq_purchase_order_items_receiving_scope", "purchase_order_items", type_="unique"
    )
