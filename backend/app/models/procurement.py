from datetime import date, datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import (
    CHAR,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class ProcurementRecord:
    id: Mapped[UUID] = mapped_column(primary_key=True, server_default=func.gen_random_uuid())
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class Supplier(ProcurementRecord, Base):
    __tablename__ = "suppliers"
    __table_args__ = (
        UniqueConstraint("organization_id", "id", name="uq_suppliers_org_id"),
        CheckConstraint("name = btrim(name) AND name <> ''", name="name"),
        Index(
            "uq_suppliers_active_name",
            "organization_id",
            text("lower(name)"),
            unique=True,
            postgresql_where=text("is_active"),
        ),
    )
    organization_id: Mapped[UUID] = mapped_column(
        ForeignKey(
            "organizations.id", name="fk_suppliers_org", ondelete="RESTRICT", onupdate="RESTRICT"
        )
    )
    name: Mapped[str] = mapped_column(String(200))
    email: Mapped[str | None] = mapped_column(String(255))
    phone: Mapped[str | None] = mapped_column(String(50))
    address: Mapped[str | None] = mapped_column(Text)
    is_active: Mapped[bool] = mapped_column(server_default=text("true"))


class SupplierProduct(ProcurementRecord, Base):
    __tablename__ = "supplier_products"
    __table_args__ = (
        UniqueConstraint(
            "organization_id", "supplier_id", "product_id", name="uq_supplier_products_relationship"
        ),
        ForeignKeyConstraint(
            ["organization_id", "supplier_id"],
            ["suppliers.organization_id", "suppliers.id"],
            name="fk_supplier_products_supplier",
            ondelete="RESTRICT",
            onupdate="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["organization_id", "product_id"],
            ["products.organization_id", "products.id"],
            name="fk_supplier_products_product",
            ondelete="RESTRICT",
            onupdate="RESTRICT",
        ),
        CheckConstraint("unit_cost >= 0 AND unit_cost < 'Infinity'::numeric", name="unit_cost"),
        CheckConstraint("lead_time_days >= 0", name="lead_time"),
        CheckConstraint(
            "minimum_order_quantity > 0 AND minimum_order_quantity < 'Infinity'::numeric",
            name="min_qty",
        ),
        CheckConstraint(
            "order_multiple > 0 AND order_multiple < 'Infinity'::numeric", name="multiple"
        ),
        Index("ix_supplier_products_org_product", "organization_id", "product_id"),
    )
    organization_id: Mapped[UUID]
    supplier_id: Mapped[UUID]
    product_id: Mapped[UUID]
    unit_cost: Mapped[Decimal] = mapped_column(Numeric(14, 4))
    lead_time_days: Mapped[int]
    minimum_order_quantity: Mapped[Decimal] = mapped_column(Numeric(14, 3))
    order_multiple: Mapped[Decimal] = mapped_column(Numeric(14, 3))
    is_active: Mapped[bool] = mapped_column(server_default=text("true"))


class PurchaseOrder(ProcurementRecord, Base):
    __tablename__ = "purchase_orders"
    __table_args__ = (
        UniqueConstraint(
            "organization_id",
            "store_id",
            "supplier_id",
            "id",
            "currency_code",
            name="uq_purchase_orders_receipt_currency",
        ),
        UniqueConstraint(
            "organization_id", "store_id", "supplier_id", "id", name="uq_purchase_orders_scope_id"
        ),
        UniqueConstraint("store_id", "order_number", name="uq_purchase_orders_store_number"),
        ForeignKeyConstraint(
            ["organization_id", "store_id"],
            ["stores.organization_id", "stores.id"],
            name="fk_purchase_orders_store",
            ondelete="RESTRICT",
            onupdate="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["organization_id", "supplier_id"],
            ["suppliers.organization_id", "suppliers.id"],
            name="fk_purchase_orders_supplier",
            ondelete="RESTRICT",
            onupdate="RESTRICT",
        ),
        CheckConstraint("order_number COLLATE \"C\" ~ '^PO-[0-9A-F]{32}$'", name="number"),
        CheckConstraint("currency_code COLLATE \"C\" ~ '^[A-Z]{3}$'", name="currency"),
        CheckConstraint(
            "status IN ('draft','ordered','partially_received','received','cancelled')",
            name="status",
        ),
        CheckConstraint(
            """(
                (status = 'draft' AND ordered_at IS NULL AND cancelled_at IS NULL)
                OR (status IN ('ordered','partially_received','received')
                    AND ordered_at IS NOT NULL AND cancelled_at IS NULL)
                OR (status = 'cancelled' AND cancelled_at IS NOT NULL)
            )
            AND (ordered_at IS NULL OR (isfinite(ordered_at) AND ordered_at >= created_at))
            AND (cancelled_at IS NULL OR (isfinite(cancelled_at) AND cancelled_at >= created_at
                AND (ordered_at IS NULL OR cancelled_at >= ordered_at)))""",
            name="state_times",
        ),
        CheckConstraint(
            "expected_delivery_date IS NULL OR isfinite(expected_delivery_date)",
            name="delivery_date",
        ),
        Index(
            "ix_purchase_orders_store_created", "organization_id", "store_id", "created_at", "id"
        ),
        Index(
            "ix_purchase_orders_store_status",
            "organization_id",
            "store_id",
            "status",
            "created_at",
            "id",
        ),
        Index("ix_purchase_orders_supplier_status", "organization_id", "supplier_id", "status"),
        Index("ix_purchase_orders_creator", "created_by"),
    )
    organization_id: Mapped[UUID]
    store_id: Mapped[UUID]
    supplier_id: Mapped[UUID]
    created_by: Mapped[UUID] = mapped_column(
        ForeignKey(
            "users.id", name="fk_purchase_orders_creator", ondelete="RESTRICT", onupdate="RESTRICT"
        )
    )
    order_number: Mapped[str] = mapped_column(String(35))
    status: Mapped[str] = mapped_column(String(24), server_default=text("'draft'"))
    currency_code: Mapped[str] = mapped_column(CHAR(3))
    ordered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    expected_delivery_date: Mapped[date | None] = mapped_column(Date)


class PurchaseOrderItem(ProcurementRecord, Base):
    __tablename__ = "purchase_order_items"
    __table_args__ = (
        UniqueConstraint("purchase_order_id", "product_id", name="uq_purchase_order_items_product"),
        UniqueConstraint(
            "organization_id",
            "store_id",
            "purchase_order_id",
            "store_product_id",
            "id",
            name="uq_purchase_order_items_receiving_scope",
        ),
        ForeignKeyConstraint(
            ["organization_id", "store_id", "supplier_id", "purchase_order_id"],
            [
                "purchase_orders.organization_id",
                "purchase_orders.store_id",
                "purchase_orders.supplier_id",
                "purchase_orders.id",
            ],
            name="fk_purchase_order_items_order",
            ondelete="RESTRICT",
            onupdate="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["organization_id", "store_id", "product_id", "store_product_id"],
            [
                "store_products.organization_id",
                "store_products.store_id",
                "store_products.product_id",
                "store_products.id",
            ],
            name="fk_purchase_order_items_listing",
            ondelete="RESTRICT",
            onupdate="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["organization_id", "supplier_id", "product_id"],
            [
                "supplier_products.organization_id",
                "supplier_products.supplier_id",
                "supplier_products.product_id",
            ],
            name="fk_purchase_order_items_supplier_product",
            ondelete="RESTRICT",
            onupdate="RESTRICT",
        ),
        CheckConstraint(
            "ordered_quantity > 0 AND ordered_quantity < 'Infinity'::numeric", name="qty"
        ),
        CheckConstraint("unit_cost >= 0 AND unit_cost < 'Infinity'::numeric", name="cost"),
        CheckConstraint(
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
            name="terms",
        ),
        Index("ix_purchase_order_items_listing", "organization_id", "store_id", "store_product_id"),
        Index(
            "ix_purchase_order_items_supplier_product",
            "organization_id",
            "supplier_id",
            "product_id",
        ),
        Index(
            "ix_purchase_order_items_org_product",
            "organization_id",
            "product_id",
            "purchase_order_id",
        ),
    )
    organization_id: Mapped[UUID]
    store_id: Mapped[UUID]
    supplier_id: Mapped[UUID]
    product_id: Mapped[UUID]
    purchase_order_id: Mapped[UUID]
    store_product_id: Mapped[UUID]
    ordered_quantity: Mapped[Decimal] = mapped_column(Numeric(14, 3))
    unit_cost: Mapped[Decimal] = mapped_column(Numeric(14, 4))
    minimum_order_quantity_snapshot: Mapped[Decimal | None] = mapped_column(Numeric(14, 3))
    order_multiple_snapshot: Mapped[Decimal | None] = mapped_column(Numeric(14, 3))
    lead_time_days_snapshot: Mapped[int | None]
