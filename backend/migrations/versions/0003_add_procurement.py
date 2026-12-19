"""add_procurement

Revision ID: 0003
Revises: 0002
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003"
down_revision: str | Sequence[str] | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_unique_constraint(
        "uq_store_products_procurement_scope",
        "store_products",
        ["organization_id", "store_id", "product_id", "id"],
    )
    op.create_table(
        "suppliers",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("email", sa.String(length=255), nullable=True),
        sa.Column("phone", sa.String(length=50), nullable=True),
        sa.Column("address", sa.Text(), nullable=True),
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("name = btrim(name) AND name <> ''", name=op.f("ck_suppliers_name")),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name="fk_suppliers_org",
            onupdate="RESTRICT",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_suppliers")),
        sa.UniqueConstraint("organization_id", "id", name="uq_suppliers_org_id"),
    )
    op.create_index(
        "uq_suppliers_active_name",
        "suppliers",
        ["organization_id", sa.literal_column("lower(name)")],
        unique=True,
        postgresql_where=sa.text("is_active"),
    )
    op.create_table(
        "purchase_orders",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("store_id", sa.Uuid(), nullable=False),
        sa.Column("supplier_id", sa.Uuid(), nullable=False),
        sa.Column("created_by", sa.Uuid(), nullable=False),
        sa.Column("order_number", sa.String(length=35), nullable=False),
        sa.Column(
            "status", sa.String(length=24), server_default=sa.text("'draft'"), nullable=False
        ),
        sa.Column("currency_code", sa.CHAR(length=3), nullable=False),
        sa.Column("ordered_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("cancelled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("expected_delivery_date", sa.Date(), nullable=True),
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            """(
                (status = 'draft' AND ordered_at IS NULL AND cancelled_at IS NULL)
                OR (status IN ('ordered','partially_received','received')
                    AND ordered_at IS NOT NULL AND cancelled_at IS NULL)
                OR (status = 'cancelled' AND cancelled_at IS NOT NULL)
            )
            AND (ordered_at IS NULL OR (isfinite(ordered_at) AND ordered_at >= created_at))
            AND (cancelled_at IS NULL OR (isfinite(cancelled_at) AND cancelled_at >= created_at
                AND (ordered_at IS NULL OR cancelled_at >= ordered_at)))""",
            name=op.f("ck_purchase_orders_state_times"),
        ),
        sa.CheckConstraint(
            "status IN ('draft','ordered','partially_received','received','cancelled')",
            name=op.f("ck_purchase_orders_status"),
        ),
        sa.CheckConstraint(
            "currency_code COLLATE \"C\" ~ '^[A-Z]{3}$'", name=op.f("ck_purchase_orders_currency")
        ),
        sa.CheckConstraint(
            "expected_delivery_date IS NULL OR isfinite(expected_delivery_date)",
            name=op.f("ck_purchase_orders_delivery_date"),
        ),
        sa.CheckConstraint(
            "order_number COLLATE \"C\" ~ '^PO-[0-9A-F]{32}$'",
            name=op.f("ck_purchase_orders_number"),
        ),
        sa.ForeignKeyConstraint(
            ["created_by"],
            ["users.id"],
            name="fk_purchase_orders_creator",
            onupdate="RESTRICT",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "store_id"],
            ["stores.organization_id", "stores.id"],
            name="fk_purchase_orders_store",
            onupdate="RESTRICT",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "supplier_id"],
            ["suppliers.organization_id", "suppliers.id"],
            name="fk_purchase_orders_supplier",
            onupdate="RESTRICT",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_purchase_orders")),
        sa.UniqueConstraint(
            "organization_id", "store_id", "supplier_id", "id", name="uq_purchase_orders_scope_id"
        ),
        sa.UniqueConstraint("store_id", "order_number", name="uq_purchase_orders_store_number"),
    )
    op.create_index("ix_purchase_orders_creator", "purchase_orders", ["created_by"], unique=False)
    op.create_index(
        "ix_purchase_orders_store_created",
        "purchase_orders",
        ["organization_id", "store_id", "created_at", "id"],
        unique=False,
    )
    op.create_index(
        "ix_purchase_orders_store_status",
        "purchase_orders",
        ["organization_id", "store_id", "status", "created_at", "id"],
        unique=False,
    )
    op.create_index(
        "ix_purchase_orders_supplier_status",
        "purchase_orders",
        ["organization_id", "supplier_id", "status"],
        unique=False,
    )
    op.create_table(
        "supplier_products",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("supplier_id", sa.Uuid(), nullable=False),
        sa.Column("product_id", sa.Uuid(), nullable=False),
        sa.Column("unit_cost", sa.Numeric(precision=14, scale=4), nullable=False),
        sa.Column("lead_time_days", sa.Integer(), nullable=False),
        sa.Column("minimum_order_quantity", sa.Numeric(precision=14, scale=3), nullable=False),
        sa.Column("order_multiple", sa.Numeric(precision=14, scale=3), nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "minimum_order_quantity > 0 AND minimum_order_quantity < 'Infinity'::numeric",
            name=op.f("ck_supplier_products_min_qty"),
        ),
        sa.CheckConstraint(
            "order_multiple > 0 AND order_multiple < 'Infinity'::numeric",
            name=op.f("ck_supplier_products_multiple"),
        ),
        sa.CheckConstraint(
            "unit_cost >= 0 AND unit_cost < 'Infinity'::numeric",
            name=op.f("ck_supplier_products_unit_cost"),
        ),
        sa.CheckConstraint("lead_time_days >= 0", name=op.f("ck_supplier_products_lead_time")),
        sa.ForeignKeyConstraint(
            ["organization_id", "product_id"],
            ["products.organization_id", "products.id"],
            name="fk_supplier_products_product",
            onupdate="RESTRICT",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "supplier_id"],
            ["suppliers.organization_id", "suppliers.id"],
            name="fk_supplier_products_supplier",
            onupdate="RESTRICT",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_supplier_products")),
        sa.UniqueConstraint(
            "organization_id", "supplier_id", "product_id", name="uq_supplier_products_relationship"
        ),
    )
    op.create_index(
        "ix_supplier_products_org_product",
        "supplier_products",
        ["organization_id", "product_id"],
        unique=False,
    )
    op.create_table(
        "purchase_order_items",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("store_id", sa.Uuid(), nullable=False),
        sa.Column("supplier_id", sa.Uuid(), nullable=False),
        sa.Column("product_id", sa.Uuid(), nullable=False),
        sa.Column("purchase_order_id", sa.Uuid(), nullable=False),
        sa.Column("store_product_id", sa.Uuid(), nullable=False),
        sa.Column("ordered_quantity", sa.Numeric(precision=14, scale=3), nullable=False),
        sa.Column("unit_cost", sa.Numeric(precision=14, scale=4), nullable=False),
        sa.Column(
            "minimum_order_quantity_snapshot", sa.Numeric(precision=14, scale=3), nullable=True
        ),
        sa.Column("order_multiple_snapshot", sa.Numeric(precision=14, scale=3), nullable=True),
        sa.Column("lead_time_days_snapshot", sa.Integer(), nullable=True),
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            """(minimum_order_quantity_snapshot IS NULL AND order_multiple_snapshot IS NULL
                    AND lead_time_days_snapshot IS NULL)
                OR (minimum_order_quantity_snapshot IS NOT NULL
                    AND order_multiple_snapshot IS NOT NULL
                    AND lead_time_days_snapshot IS NOT NULL
                    AND minimum_order_quantity_snapshot > 0
                    AND minimum_order_quantity_snapshot < 'Infinity'::numeric
                    AND order_multiple_snapshot > 0
                    AND order_multiple_snapshot < 'Infinity'::numeric
                    AND lead_time_days_snapshot >= 0
                    AND ordered_quantity >= minimum_order_quantity_snapshot
                    AND mod(ordered_quantity, NULLIF(order_multiple_snapshot, 0)) = 0)""",
            name=op.f("ck_purchase_order_items_terms"),
        ),
        sa.CheckConstraint(
            "ordered_quantity > 0 AND ordered_quantity < 'Infinity'::numeric",
            name=op.f("ck_purchase_order_items_qty"),
        ),
        sa.CheckConstraint(
            "unit_cost >= 0 AND unit_cost < 'Infinity'::numeric",
            name=op.f("ck_purchase_order_items_cost"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "store_id", "product_id", "store_product_id"],
            [
                "store_products.organization_id",
                "store_products.store_id",
                "store_products.product_id",
                "store_products.id",
            ],
            name="fk_purchase_order_items_listing",
            onupdate="RESTRICT",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "store_id", "supplier_id", "purchase_order_id"],
            [
                "purchase_orders.organization_id",
                "purchase_orders.store_id",
                "purchase_orders.supplier_id",
                "purchase_orders.id",
            ],
            name="fk_purchase_order_items_order",
            onupdate="RESTRICT",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "supplier_id", "product_id"],
            [
                "supplier_products.organization_id",
                "supplier_products.supplier_id",
                "supplier_products.product_id",
            ],
            name="fk_purchase_order_items_supplier_product",
            onupdate="RESTRICT",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_purchase_order_items")),
        sa.UniqueConstraint(
            "purchase_order_id", "product_id", name="uq_purchase_order_items_product"
        ),
    )
    op.create_index(
        "ix_purchase_order_items_listing",
        "purchase_order_items",
        ["organization_id", "store_id", "store_product_id"],
        unique=False,
    )
    op.create_index(
        "ix_purchase_order_items_org_product",
        "purchase_order_items",
        ["organization_id", "product_id", "purchase_order_id"],
        unique=False,
    )
    op.create_index(
        "ix_purchase_order_items_supplier_product",
        "purchase_order_items",
        ["organization_id", "supplier_id", "product_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_purchase_order_items_supplier_product", table_name="purchase_order_items")
    op.drop_index("ix_purchase_order_items_org_product", table_name="purchase_order_items")
    op.drop_index("ix_purchase_order_items_listing", table_name="purchase_order_items")
    op.drop_table("purchase_order_items")
    op.drop_index("ix_supplier_products_org_product", table_name="supplier_products")
    op.drop_table("supplier_products")
    op.drop_index("ix_purchase_orders_supplier_status", table_name="purchase_orders")
    op.drop_index("ix_purchase_orders_store_status", table_name="purchase_orders")
    op.drop_index("ix_purchase_orders_store_created", table_name="purchase_orders")
    op.drop_index("ix_purchase_orders_creator", table_name="purchase_orders")
    op.drop_table("purchase_orders")
    op.drop_index(
        "uq_suppliers_active_name", table_name="suppliers", postgresql_where=sa.text("is_active")
    )
    op.drop_table("suppliers")
    op.drop_constraint("uq_store_products_procurement_scope", "store_products", type_="unique")
