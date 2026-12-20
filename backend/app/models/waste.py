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
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.models.inventory import FINGERPRINT_CHECK, KEY_CHECK, NOTES_CHECK, InventoryRecord
from app.models.sales import CURRENCY_CHECK, PRICE_CHECK, QUANTITY_CHECK


class WasteRecord(InventoryRecord, Base):
    __tablename__ = "waste_records"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "store_id", "store_product_id", "batch_id"],
            [
                "inventory_batches.organization_id",
                "inventory_batches.store_id",
                "inventory_batches.store_product_id",
                "inventory_batches.id",
            ],
            name="fk_waste_records_batch",
            ondelete="RESTRICT",
            onupdate="RESTRICT",
        ),
        UniqueConstraint(
            "organization_id",
            "store_id",
            "recorded_by",
            "idempotency_key",
            name="uq_waste_records_idempotency",
        ),
        UniqueConstraint(
            "organization_id",
            "store_id",
            "batch_id",
            "id",
            "ledger_delta",
            "recorded_by",
            "wasted_at",
            name="uq_waste_records_movement",
        ),
        CheckConstraint(QUANTITY_CHECK, name="quantity"),
        CheckConstraint(PRICE_CHECK.format("unit_acquisition_cost"), name="cost"),
        CheckConstraint(CURRENCY_CHECK.format("acquisition_currency_code"), name="currency"),
        CheckConstraint(
            "acquisition_cost_origin IN ('purchase_order', 'documented', 'estimated')",
            name="cost_origin",
        ),
        CheckConstraint(
            "reason IN ('expired', 'spoiled', 'damaged', 'quality_issue', 'other')", name="reason"
        ),
        CheckConstraint(NOTES_CHECK, name="notes"),
        CheckConstraint(
            "reason NOT IN ('quality_issue', 'other') OR notes IS NOT NULL", name="required_notes"
        ),
        CheckConstraint("isfinite(wasted_at) AND isfinite(created_at)", name="timestamps"),
        CheckConstraint(KEY_CHECK, name="key"),
        CheckConstraint(FINGERPRINT_CHECK, name="fingerprint"),
        Index(
            "ix_waste_records_scope_time",
            "organization_id",
            "store_id",
            text("wasted_at DESC"),
            "id",
        ),
        Index(
            "ix_waste_records_batch_time",
            "organization_id",
            "store_id",
            "batch_id",
            text("wasted_at DESC"),
            "id",
        ),
        Index(
            "ix_waste_records_listing_time",
            "organization_id",
            "store_id",
            "store_product_id",
            text("wasted_at DESC"),
            "id",
        ),
        Index("ix_waste_records_actor", "recorded_by"),
    )

    organization_id: Mapped[UUID]
    store_id: Mapped[UUID]
    store_product_id: Mapped[UUID]
    batch_id: Mapped[UUID]
    recorded_by: Mapped[UUID] = mapped_column(
        ForeignKey(
            "users.id", name="fk_waste_records_actor", ondelete="RESTRICT", onupdate="RESTRICT"
        )
    )
    quantity: Mapped[Decimal] = mapped_column(Numeric())
    reason: Mapped[str] = mapped_column(String(24))
    notes: Mapped[str | None] = mapped_column(Text)
    unit_acquisition_cost: Mapped[Decimal] = mapped_column(Numeric())
    acquisition_currency_code: Mapped[str] = mapped_column(CHAR(3))
    acquisition_cost_origin: Mapped[str] = mapped_column(String(24))
    wasted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    idempotency_key: Mapped[str] = mapped_column(String(128, collation="C"))
    request_fingerprint: Mapped[bytes]
    fingerprint_version: Mapped[int] = mapped_column(SmallInteger)
    ledger_delta: Mapped[Decimal] = mapped_column(
        Numeric(14, 3), Computed("-quantity", persisted=True)
    )
