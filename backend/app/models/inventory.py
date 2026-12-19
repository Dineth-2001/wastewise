from datetime import date, datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Numeric,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class InventoryRecord:
    id: Mapped[UUID] = mapped_column(primary_key=True, server_default=func.gen_random_uuid())
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class InventoryReceipt(InventoryRecord, Base):
    __tablename__ = "inventory_receipts"
    __table_args__ = (
        UniqueConstraint(
            "organization_id",
            "store_id",
            "purchase_order_id",
            "id",
            name="uq_inventory_receipts_scope",
        ),
        UniqueConstraint(
            "organization_id",
            "store_id",
            "received_by",
            "idempotency_key",
            name="uq_inventory_receipts_idempotency",
        ),
        ForeignKeyConstraint(
            ["organization_id", "store_id", "supplier_id", "purchase_order_id"],
            [
                "purchase_orders.organization_id",
                "purchase_orders.store_id",
                "purchase_orders.supplier_id",
                "purchase_orders.id",
            ],
            name="fk_inventory_receipts_order",
            ondelete="RESTRICT",
            onupdate="RESTRICT",
        ),
        CheckConstraint("isfinite(received_at)", name="received_at"),
        CheckConstraint(
            "order_status_after IN ('partially_received', 'received')", name="order_status_after"
        ),
        CheckConstraint("idempotency_key ~ '^[A-Za-z0-9._~-]{1,128}$'", name="idempotency_key"),
        CheckConstraint(
            "octet_length(request_fingerprint) = 32 AND fingerprint_version > 0", name="fingerprint"
        ),
        CheckConstraint(
            "delivery_reference IS NULL OR "
            "(delivery_reference = btrim(delivery_reference) AND delivery_reference <> '')",
            name="reference",
        ),
        CheckConstraint(
            "notes IS NULL OR (notes = btrim(notes) AND length(notes) BETWEEN 1 AND 2000)",
            name="notes",
        ),
        Index(
            "ix_inventory_receipts_scope_received",
            "organization_id",
            "store_id",
            "received_at",
            "id",
        ),
        Index(
            "ix_inventory_receipts_scope_order",
            "organization_id",
            "store_id",
            "purchase_order_id",
            "received_at",
            "id",
        ),
        Index("ix_inventory_receipts_actor", "received_by"),
    )
    organization_id: Mapped[UUID]
    store_id: Mapped[UUID]
    purchase_order_id: Mapped[UUID]
    supplier_id: Mapped[UUID]
    received_by: Mapped[UUID] = mapped_column(
        ForeignKey(
            "users.id", name="fk_inventory_receipts_actor", ondelete="RESTRICT", onupdate="RESTRICT"
        )
    )
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    delivery_reference: Mapped[str | None] = mapped_column(String(100))
    notes: Mapped[str | None] = mapped_column(Text)
    order_status_after: Mapped[str] = mapped_column(String(24))
    idempotency_key: Mapped[str] = mapped_column(String(128, collation="C"))
    request_fingerprint: Mapped[bytes]
    fingerprint_version: Mapped[int] = mapped_column(SmallInteger, server_default=text("1"))


class InventoryBatch(InventoryRecord, Base):
    __tablename__ = "inventory_batches"
    __table_args__ = (
        UniqueConstraint("organization_id", "store_id", "id", name="uq_inventory_batches_scope"),
        ForeignKeyConstraint(
            ["organization_id", "store_id", "purchase_order_id", "receipt_id"],
            [
                "inventory_receipts.organization_id",
                "inventory_receipts.store_id",
                "inventory_receipts.purchase_order_id",
                "inventory_receipts.id",
            ],
            name="fk_inventory_batches_receipt",
            ondelete="RESTRICT",
            onupdate="RESTRICT",
        ),
        ForeignKeyConstraint(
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
            ondelete="RESTRICT",
            onupdate="RESTRICT",
        ),
        CheckConstraint("batch_number = btrim(batch_number) AND batch_number <> ''", name="number"),
        CheckConstraint(
            "initial_quantity > 0 AND initial_quantity < 'Infinity'::numeric", name="initial_qty"
        ),
        CheckConstraint(
            "current_quantity >= 0 AND current_quantity < 'Infinity'::numeric", name="current_qty"
        ),
        CheckConstraint("unit_cost >= 0 AND unit_cost < 'Infinity'::numeric", name="cost"),
        CheckConstraint(
            "(manufactured_date IS NULL OR isfinite(manufactured_date)) "
            "AND (expiry_date IS NULL OR isfinite(expiry_date)) "
            "AND (manufactured_date IS NULL OR expiry_date IS NULL "
            "OR expiry_date >= manufactured_date)",
            name="dates",
        ),
        CheckConstraint("isfinite(received_at)", name="received_at"),
        CheckConstraint("status IN ('available', 'quarantined', 'closed')", name="status"),
        CheckConstraint("status <> 'closed' OR current_quantity = 0", name="closed_empty"),
        Index(
            "ix_inventory_batches_scope_received",
            "organization_id",
            "store_id",
            "received_at",
            "id",
        ),
        Index(
            "ix_inventory_batches_scope_receipt",
            "organization_id",
            "store_id",
            "receipt_id",
            "received_at",
            "id",
        ),
        Index(
            "ix_inventory_batches_scope_order_item",
            "organization_id",
            "store_id",
            "purchase_order_id",
            "purchase_order_item_id",
            "store_product_id",
        ),
        Index(
            "ix_inventory_batches_scope_expiry", "organization_id", "store_id", "expiry_date", "id"
        ),
        Index(
            "ix_inventory_batches_positive_stock",
            "organization_id",
            "store_id",
            "store_product_id",
            postgresql_where=text("current_quantity > 0"),
        ),
    )
    organization_id: Mapped[UUID]
    store_id: Mapped[UUID]
    store_product_id: Mapped[UUID]
    purchase_order_id: Mapped[UUID]
    purchase_order_item_id: Mapped[UUID]
    receipt_id: Mapped[UUID]
    batch_number: Mapped[str] = mapped_column(String(100))
    initial_quantity: Mapped[Decimal] = mapped_column(Numeric(14, 3))
    current_quantity: Mapped[Decimal] = mapped_column(Numeric(14, 3))
    unit_cost: Mapped[Decimal] = mapped_column(Numeric(14, 4))
    manufactured_date: Mapped[date | None] = mapped_column(Date)
    expiry_date: Mapped[date | None] = mapped_column(Date)
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(24), server_default=text("'available'"))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class InventoryMovement(InventoryRecord, Base):
    __tablename__ = "inventory_movements"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "store_id", "batch_id"],
            [
                "inventory_batches.organization_id",
                "inventory_batches.store_id",
                "inventory_batches.id",
            ],
            name="fk_inventory_movements_batch",
            ondelete="RESTRICT",
            onupdate="RESTRICT",
        ),
        CheckConstraint("movement_type = 'RECEIVE'", name="type"),
        CheckConstraint(
            "quantity_delta > 0 AND quantity_delta < 'Infinity'::numeric", name="delta"
        ),
        CheckConstraint("isfinite(occurred_at)", name="occurred_at"),
        CheckConstraint(
            "notes IS NULL OR (notes = btrim(notes) AND length(notes) BETWEEN 1 AND 2000)",
            name="notes",
        ),
        Index(
            "uq_inventory_movements_receive_batch",
            "batch_id",
            unique=True,
            postgresql_where=text("movement_type = 'RECEIVE'"),
        ),
        Index(
            "ix_inventory_movements_scope_batch",
            "organization_id",
            "store_id",
            "batch_id",
            "occurred_at",
            "id",
        ),
        Index(
            "ix_inventory_movements_scope_time", "organization_id", "store_id", "occurred_at", "id"
        ),
        Index("ix_inventory_movements_actor", "performed_by"),
    )
    organization_id: Mapped[UUID]
    store_id: Mapped[UUID]
    batch_id: Mapped[UUID]
    movement_type: Mapped[str] = mapped_column(String(24))
    quantity_delta: Mapped[Decimal] = mapped_column(Numeric(14, 3))
    performed_by: Mapped[UUID] = mapped_column(
        ForeignKey(
            "users.id",
            name="fk_inventory_movements_actor",
            ondelete="RESTRICT",
            onupdate="RESTRICT",
        )
    )
    notes: Mapped[str | None] = mapped_column(Text)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
