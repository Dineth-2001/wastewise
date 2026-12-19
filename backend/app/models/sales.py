from datetime import datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import (
    CHAR,
    CheckConstraint,
    Computed,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Numeric,
    SmallInteger,
    String,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base

SCOPE = ["organization_id", "store_id"]
LISTING = [*SCOPE, "store_product_id"]
CURRENCY_CHECK = "{} COLLATE \"C\" ~ '^[A-Z]{{3}}$'"
QUANTITY_CHECK = "quantity > 0 AND quantity <= 99999999999.999 AND scale(quantity) <= 3"
PRICE_CHECK = "{0} >= 0 AND {0} <= 9999999999.9999 AND scale({0}) <= 4"


class SaleRecord:
    id: Mapped[UUID] = mapped_column(primary_key=True, server_default=func.gen_random_uuid())
    organization_id: Mapped[UUID]
    store_id: Mapped[UUID]
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Sale(SaleRecord, Base):
    __tablename__ = "sales"
    __table_args__ = (
        UniqueConstraint(*SCOPE, "id", name="uq_sales_scope"),
        UniqueConstraint(*SCOPE, "transaction_number", name="uq_sales_number"),
        UniqueConstraint(*SCOPE, "recorded_by", "idempotency_key", name="uq_sales_idempotency"),
        ForeignKeyConstraint(
            SCOPE,
            ["stores.organization_id", "stores.id"],
            name="fk_sales_store",
            ondelete="RESTRICT",
            onupdate="RESTRICT",
        ),
        CheckConstraint(
            "transaction_number = 'SAL-' || upper(replace(id::text, '-', ''))", name="number"
        ),
        CheckConstraint(
            "external_reference IS NULL OR (external_reference = "
            "btrim(external_reference) AND external_reference <> '')",
            name="reference",
        ),
        CheckConstraint(CURRENCY_CHECK.format("currency_code"), name="currency"),
        CheckConstraint("isfinite(sold_at) AND isfinite(created_at)", name="timestamps"),
        CheckConstraint("idempotency_key ~ '^[A-Za-z0-9._~-]{1,128}$'", name="key"),
        CheckConstraint(
            "octet_length(request_fingerprint) = 32 AND fingerprint_version > 0", name="fingerprint"
        ),
        Index("ix_sales_scope_sold", *SCOPE, text("sold_at DESC"), "id"),
        Index("ix_sales_scope_actor_sold", *SCOPE, "recorded_by", text("sold_at DESC"), "id"),
        Index("ix_sales_actor", "recorded_by"),
    )
    recorded_by: Mapped[UUID] = mapped_column(
        ForeignKey("users.id", name="fk_sales_actor", ondelete="RESTRICT", onupdate="RESTRICT")
    )
    transaction_number: Mapped[str] = mapped_column(String(36))
    external_reference: Mapped[str | None] = mapped_column(String(100))
    currency_code: Mapped[str] = mapped_column(CHAR(3))
    sold_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    idempotency_key: Mapped[str] = mapped_column(String(128, collation="C"))
    request_fingerprint: Mapped[bytes]
    fingerprint_version: Mapped[int] = mapped_column(SmallInteger)


class SaleItem(SaleRecord, Base):
    __tablename__ = "sale_items"
    __table_args__ = (
        UniqueConstraint(*LISTING, "id", name="uq_sale_items_scope"),
        UniqueConstraint("sale_id", "store_product_id", name="uq_sale_items_listing"),
        ForeignKeyConstraint(
            [*SCOPE, "sale_id"],
            ["sales.organization_id", "sales.store_id", "sales.id"],
            name="fk_sale_items_sale",
            ondelete="RESTRICT",
            onupdate="RESTRICT",
        ),
        ForeignKeyConstraint(
            LISTING,
            ["store_products.organization_id", "store_products.store_id", "store_products.id"],
            name="fk_sale_items_listing",
            ondelete="RESTRICT",
            onupdate="RESTRICT",
        ),
        CheckConstraint(QUANTITY_CHECK, name="quantity"),
        CheckConstraint(PRICE_CHECK.format("unit_list_price"), name="list_price"),
        CheckConstraint(
            PRICE_CHECK.format("unit_selling_price") + " AND unit_selling_price <= unit_list_price",
            name="selling_price",
        ),
        Index("ix_sale_items_listing_sales", *LISTING, "sale_id"),
    )
    sale_id: Mapped[UUID]
    store_product_id: Mapped[UUID]
    quantity: Mapped[Decimal] = mapped_column(Numeric())
    unit_list_price: Mapped[Decimal] = mapped_column(Numeric())
    unit_selling_price: Mapped[Decimal] = mapped_column(Numeric())


class SaleAllocation(SaleRecord, Base):
    __tablename__ = "sale_allocations"
    __table_args__ = (
        UniqueConstraint("sale_item_id", "batch_id", name="uq_sale_allocations_item_batch"),
        UniqueConstraint(
            "sale_item_id", "allocation_sequence", name="uq_sale_allocations_sequence"
        ),
        UniqueConstraint(
            *SCOPE, "batch_id", "id", "ledger_delta", name="uq_sale_allocations_movement"
        ),
        ForeignKeyConstraint(
            [*LISTING, "sale_item_id"],
            [f"sale_items.{name}" for name in (*LISTING, "id")],
            name="fk_sale_allocations_item",
            ondelete="RESTRICT",
            onupdate="RESTRICT",
        ),
        ForeignKeyConstraint(
            [*LISTING, "batch_id"],
            [f"inventory_batches.{name}" for name in (*LISTING, "id")],
            name="fk_sale_allocations_batch",
            ondelete="RESTRICT",
            onupdate="RESTRICT",
        ),
        CheckConstraint(QUANTITY_CHECK, name="quantity"),
        CheckConstraint("allocation_sequence BETWEEN 1 AND 200", name="sequence"),
        CheckConstraint(PRICE_CHECK.format("unit_acquisition_cost"), name="cost"),
        CheckConstraint(CURRENCY_CHECK.format("acquisition_currency_code"), name="currency"),
        CheckConstraint(
            "acquisition_cost_origin IN ('purchase_order', 'documented', 'estimated')",
            name="cost_origin",
        ),
        Index("ix_sale_allocations_batch", *LISTING, "batch_id"),
    )
    sale_item_id: Mapped[UUID]
    store_product_id: Mapped[UUID]
    batch_id: Mapped[UUID]
    allocation_sequence: Mapped[int] = mapped_column(SmallInteger)
    quantity: Mapped[Decimal] = mapped_column(Numeric())
    ledger_delta: Mapped[Decimal] = mapped_column(
        Numeric(14, 3), Computed("-quantity", persisted=True)
    )
    unit_acquisition_cost: Mapped[Decimal] = mapped_column(Numeric())
    acquisition_currency_code: Mapped[str] = mapped_column(CHAR(3))
    acquisition_cost_origin: Mapped[str] = mapped_column(String(24))
