from datetime import date, datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import (
    CHAR,
    BigInteger,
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

RECEIPT_SOURCE = (
    "(source_type = 'purchase_order' AND purchase_order_id IS NOT NULL "
    "AND supplier_id IS NOT NULL AND order_status_after IS NOT NULL "
    "AND order_status_after IN ('partially_received', 'received')) OR "
    "(source_type = 'opening_stock' AND purchase_order_id IS NULL "
    "AND supplier_id IS NULL AND order_status_after IS NULL AND notes IS NOT NULL)"
)
BATCH_SOURCE = (
    "(source_type = 'purchase_order' AND purchase_order_id IS NOT NULL "
    "AND purchase_order_item_id IS NOT NULL AND acquisition_cost_origin = 'purchase_order') OR "
    "(source_type = 'opening_stock' AND purchase_order_id IS NULL "
    "AND purchase_order_item_id IS NULL AND acquisition_cost_origin IN ('documented', 'estimated'))"
)
KEY_CHECK = "idempotency_key ~ '^[A-Za-z0-9._~-]{1,128}$'"
FINGERPRINT_CHECK = "octet_length(request_fingerprint) = 32 AND fingerprint_version > 0"
NOTES_CHECK = "notes IS NULL OR (notes = btrim(notes) AND length(notes) BETWEEN 1 AND 2000)"
MOVEMENT_DELTA = (
    "quantity_delta > '-Infinity'::numeric AND quantity_delta < 'Infinity'::numeric "
    "AND ((movement_type IN ('RECEIVE', 'ADJUSTMENT_IN') AND quantity_delta > 0) "
    "OR (movement_type IN ('ADJUSTMENT_OUT', 'SALE', 'WASTE') AND quantity_delta < 0))"
)
ADJUSTMENT_FIELDS = (
    "(movement_type IN ('RECEIVE', 'SALE', 'WASTE') AND reason IS NULL AND quantity_before IS NULL "
    "AND quantity_after IS NULL AND status_after IS NULL AND idempotency_key IS NULL "
    "AND request_fingerprint IS NULL AND fingerprint_version IS NULL) OR "
    "(movement_type IN ('ADJUSTMENT_IN', 'ADJUSTMENT_OUT') AND reason IS NOT NULL "
    "AND reason IN ('stock_count_correction', 'data_entry_error', "
    "'unexplained_discrepancy', 'other') "
    "AND quantity_before IS NOT NULL AND quantity_before >= 0 "
    "AND quantity_before < 'Infinity'::numeric "
    "AND quantity_after IS NOT NULL AND quantity_after >= 0 "
    "AND quantity_after < 'Infinity'::numeric "
    "AND quantity_after = quantity_before + quantity_delta "
    "AND status_after IS NOT NULL AND "
    "((status_after = 'closed' AND quantity_after = 0) OR "
    "(status_after IN ('available', 'quarantined') AND quantity_after > 0)) "
    "AND notes IS NOT NULL AND idempotency_key IS NOT NULL AND "
    + KEY_CHECK
    + " AND request_fingerprint IS NOT NULL AND fingerprint_version IS NOT NULL AND "
    + FINGERPRINT_CHECK
    + ")"
)
STATUS_TRANSITION = (
    "(previous_status = 'available' AND new_status = 'quarantined' "
    "AND reason IN ('quality_hold', 'safety_hold', 'inventory_review', 'other')) OR "
    "(previous_status = 'quarantined' AND new_status = 'available' "
    "AND reason = 'hold_resolved') OR "
    "(previous_status IN ('available', 'quarantined') AND new_status = 'closed' "
    "AND reason = 'zero_balance')"
)
LIFECYCLE_RESULT = (
    "(operation = 'quarantine' AND resulting_status = 'quarantined' "
    "AND event_previous_status = 'available') OR "
    "(operation = 'release' AND resulting_status = 'available' "
    "AND event_previous_status = 'quarantined')"
)
BATCH_SCOPE = ["organization_id", "store_id", "batch_id"]
EVENT_LINK = [*BATCH_SCOPE, "performed_by", "previous_status", "new_status", "id"]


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
            "source_type",
            "idempotency_key",
            name="uq_inventory_receipts_idempotency",
        ),
        UniqueConstraint(
            "organization_id",
            "store_id",
            "source_type",
            "id",
            name="uq_inventory_receipts_source_scope",
        ),
        ForeignKeyConstraint(
            ["organization_id", "store_id"],
            ["stores.organization_id", "stores.id"],
            name="fk_inventory_receipts_store",
            ondelete="RESTRICT",
            onupdate="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["organization_id", "store_id", "supplier_id", "purchase_order_id", "currency_code"],
            [
                "purchase_orders.organization_id",
                "purchase_orders.store_id",
                "purchase_orders.supplier_id",
                "purchase_orders.id",
                "purchase_orders.currency_code",
            ],
            name="fk_inventory_receipts_order",
            ondelete="RESTRICT",
            onupdate="RESTRICT",
        ),
        CheckConstraint("isfinite(received_at)", name="received_at"),
        CheckConstraint(RECEIPT_SOURCE, name="source"),
        CheckConstraint("currency_code COLLATE \"C\" ~ '^[A-Z]{3}$'", name="currency"),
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
    source_type: Mapped[str] = mapped_column(String(24))
    currency_code: Mapped[str] = mapped_column(CHAR(3))
    purchase_order_id: Mapped[UUID | None]
    supplier_id: Mapped[UUID | None]
    received_by: Mapped[UUID] = mapped_column(
        ForeignKey(
            "users.id", name="fk_inventory_receipts_actor", ondelete="RESTRICT", onupdate="RESTRICT"
        )
    )
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    delivery_reference: Mapped[str | None] = mapped_column(String(100))
    notes: Mapped[str | None] = mapped_column(Text)
    order_status_after: Mapped[str | None] = mapped_column(String(24))
    idempotency_key: Mapped[str] = mapped_column(String(128, collation="C"))
    request_fingerprint: Mapped[bytes]
    fingerprint_version: Mapped[int] = mapped_column(SmallInteger, server_default=text("1"))


class InventoryBatch(InventoryRecord, Base):
    __tablename__ = "inventory_batches"
    __table_args__ = (
        UniqueConstraint("organization_id", "store_id", "id", name="uq_inventory_batches_scope"),
        UniqueConstraint(
            "organization_id",
            "store_id",
            "store_product_id",
            "id",
            name="uq_inventory_batches_sale_scope",
        ),
        CheckConstraint(BATCH_SOURCE, name="source"),
        ForeignKeyConstraint(
            ["organization_id", "store_id", "source_type", "receipt_id"],
            [
                "inventory_receipts.organization_id",
                "inventory_receipts.store_id",
                "inventory_receipts.source_type",
                "inventory_receipts.id",
            ],
            name="fk_inventory_batches_source_receipt",
            ondelete="RESTRICT",
            onupdate="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["organization_id", "store_id", "store_product_id"],
            ["store_products.organization_id", "store_products.store_id", "store_products.id"],
            name="fk_inventory_batches_listing",
            ondelete="RESTRICT",
            onupdate="RESTRICT",
        ),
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
            "ix_inventory_batches_fefo",
            "organization_id",
            "store_id",
            "store_product_id",
            "expiry_date",
            "received_at",
            "id",
            postgresql_where=text("status = 'available' AND current_quantity > 0"),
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
    source_type: Mapped[str] = mapped_column(String(24))
    acquisition_cost_origin: Mapped[str] = mapped_column(String(24))
    purchase_order_id: Mapped[UUID | None]
    purchase_order_item_id: Mapped[UUID | None]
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
        ForeignKeyConstraint(
            ["organization_id", "store_id", "batch_id", "sale_allocation_id", "quantity_delta"],
            [
                "sale_allocations.organization_id",
                "sale_allocations.store_id",
                "sale_allocations.batch_id",
                "sale_allocations.id",
                "sale_allocations.ledger_delta",
            ],
            name="fk_inventory_movements_sale_allocation",
            ondelete="RESTRICT",
            onupdate="RESTRICT",
        ),
        CheckConstraint(
            "(movement_type = 'SALE' AND sale_allocation_id IS NOT NULL) OR "
            "(movement_type <> 'SALE' AND sale_allocation_id IS NULL)",
            name="sale_allocation",
        ),
        Index(
            "uq_inventory_movements_sale_allocation",
            "sale_allocation_id",
            unique=True,
            postgresql_where=text("sale_allocation_id IS NOT NULL"),
        ),
        ForeignKeyConstraint(
            [
                "organization_id",
                "store_id",
                "batch_id",
                "waste_record_id",
                "quantity_delta",
                "performed_by",
                "occurred_at",
            ],
            [
                "waste_records.organization_id",
                "waste_records.store_id",
                "waste_records.batch_id",
                "waste_records.id",
                "waste_records.ledger_delta",
                "waste_records.recorded_by",
                "waste_records.wasted_at",
            ],
            name="fk_inventory_movements_waste_record",
            ondelete="RESTRICT",
            onupdate="RESTRICT",
        ),
        CheckConstraint(
            "(movement_type = 'WASTE' AND waste_record_id IS NOT NULL "
            "AND organization_id IS NOT NULL AND store_id IS NOT NULL AND batch_id IS NOT NULL "
            "AND quantity_delta IS NOT NULL AND performed_by IS NOT NULL "
            "AND occurred_at IS NOT NULL "
            "AND sale_allocation_id IS NULL AND notes IS NULL) OR "
            "(movement_type <> 'WASTE' AND waste_record_id IS NULL)",
            name="waste_record",
        ),
        Index(
            "uq_inventory_movements_waste_record",
            "waste_record_id",
            unique=True,
            postgresql_where=text("waste_record_id IS NOT NULL"),
        ),
        CheckConstraint(MOVEMENT_DELTA, name="delta"),
        CheckConstraint(ADJUSTMENT_FIELDS, name="adjustment_fields"),
        Index(
            "uq_inventory_movements_adjustment_key",
            "organization_id",
            "store_id",
            "performed_by",
            "idempotency_key",
            unique=True,
            postgresql_where=text("movement_type IN ('ADJUSTMENT_IN', 'ADJUSTMENT_OUT')"),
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
    sale_allocation_id: Mapped[UUID | None]
    waste_record_id: Mapped[UUID | None]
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

    reason: Mapped[str | None] = mapped_column(String(32))
    quantity_before: Mapped[Decimal | None] = mapped_column(Numeric(14, 3))
    quantity_after: Mapped[Decimal | None] = mapped_column(Numeric(14, 3))
    status_after: Mapped[str | None] = mapped_column(String(24))
    idempotency_key: Mapped[str | None] = mapped_column(String(128, collation="C"))
    request_fingerprint: Mapped[bytes | None]
    fingerprint_version: Mapped[int | None] = mapped_column(SmallInteger)


class InventoryBatchStatusEvent(InventoryRecord, Base):
    __tablename__ = "inventory_batch_status_events"
    __table_args__ = (
        UniqueConstraint(*BATCH_SCOPE, "sequence", name="uq_inventory_status_events_sequence"),
        UniqueConstraint(*EVENT_LINK, name="uq_inventory_status_events_result"),
        ForeignKeyConstraint(
            BATCH_SCOPE,
            [
                "inventory_batches.organization_id",
                "inventory_batches.store_id",
                "inventory_batches.id",
            ],
            name="fk_inventory_status_events_batch",
            ondelete="RESTRICT",
            onupdate="RESTRICT",
        ),
        CheckConstraint("sequence > 0", name="sequence"),
        CheckConstraint(STATUS_TRANSITION, name="transition"),
        CheckConstraint(NOTES_CHECK, name="notes"),
        CheckConstraint("isfinite(occurred_at)", name="occurred_at"),
        Index("ix_inventory_status_events_actor", "performed_by"),
    )
    organization_id: Mapped[UUID]
    store_id: Mapped[UUID]
    batch_id: Mapped[UUID]
    sequence: Mapped[int] = mapped_column(BigInteger)
    previous_status: Mapped[str] = mapped_column(String(24))
    new_status: Mapped[str] = mapped_column(String(24))
    reason: Mapped[str] = mapped_column(String(32))
    notes: Mapped[str | None] = mapped_column(Text)
    performed_by: Mapped[UUID] = mapped_column(
        ForeignKey(
            "users.id",
            name="fk_inventory_status_events_actor",
            ondelete="RESTRICT",
            onupdate="RESTRICT",
        )
    )
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class InventoryBatchLifecycleRequest(InventoryRecord, Base):
    __tablename__ = "inventory_batch_lifecycle_requests"
    __table_args__ = (
        UniqueConstraint(
            "organization_id",
            "store_id",
            "performed_by",
            "operation",
            "idempotency_key",
            name="uq_inventory_lifecycle_requests_key",
        ),
        UniqueConstraint("status_event_id", name="uq_inventory_lifecycle_requests_event"),
        ForeignKeyConstraint(
            BATCH_SCOPE,
            [
                "inventory_batches.organization_id",
                "inventory_batches.store_id",
                "inventory_batches.id",
            ],
            name="fk_inventory_lifecycle_requests_batch",
            ondelete="RESTRICT",
            onupdate="RESTRICT",
        ),
        ForeignKeyConstraint(
            [
                *BATCH_SCOPE,
                "performed_by",
                "event_previous_status",
                "resulting_status",
                "status_event_id",
            ],
            [f"inventory_batch_status_events.{column}" for column in EVENT_LINK],
            name="fk_inventory_lifecycle_requests_event",
            ondelete="RESTRICT",
            onupdate="RESTRICT",
        ),
        CheckConstraint(LIFECYCLE_RESULT, name="result"),
        CheckConstraint(KEY_CHECK, name="key"),
        CheckConstraint(FINGERPRINT_CHECK, name="fingerprint"),
        Index("ix_inventory_lifecycle_requests_batch", *BATCH_SCOPE),
        Index("ix_inventory_lifecycle_requests_actor", "performed_by"),
    )
    organization_id: Mapped[UUID]
    store_id: Mapped[UUID]
    batch_id: Mapped[UUID]
    performed_by: Mapped[UUID] = mapped_column(
        ForeignKey(
            "users.id",
            name="fk_inventory_lifecycle_requests_actor",
            ondelete="RESTRICT",
            onupdate="RESTRICT",
        )
    )
    operation: Mapped[str] = mapped_column(String(24))
    idempotency_key: Mapped[str] = mapped_column(String(128, collation="C"))
    request_fingerprint: Mapped[bytes]
    fingerprint_version: Mapped[int] = mapped_column(SmallInteger)
    resulting_status: Mapped[str] = mapped_column(String(24))
    event_previous_status: Mapped[str] = mapped_column(String(24))
    status_event_id: Mapped[UUID | None]
