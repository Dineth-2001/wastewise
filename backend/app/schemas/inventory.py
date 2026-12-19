import re
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import (
    AfterValidator,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    field_serializer,
    model_validator,
)

from app.schemas.catalogue import Page, PageQuery, RequestModel, trimmed
from app.schemas.procurement import DeliveryDate, PositiveQuantity

KEY_PATTERN = r"^[A-Za-z0-9._~-]{1,128}$"
BODY_LIMIT = 256 * 1024


def receipt_text(value: str) -> str:
    value = trimmed(value)
    value.encode("utf-8")
    return value


BatchNumber = Annotated[str, AfterValidator(receipt_text), Field(min_length=1, max_length=100)]
DeliveryReference = Annotated[
    str, AfterValidator(receipt_text), Field(min_length=1, max_length=100)
]
Notes = Annotated[str, AfterValidator(receipt_text), Field(min_length=1, max_length=2000)]
BatchStatus = Literal["available", "quarantined", "closed"]


def timestamp(value: object) -> datetime:
    if not isinstance(value, str) or not re.fullmatch(
        r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}"
        r"(?:\.[0-9]{1,6})?(?:Z|[+-][0-9]{2}:[0-9]{2})",
        value,
    ):
        raise ValueError("Expected a timestamp with a timezone offset")
    return datetime.fromisoformat(value)


Timestamp = Annotated[datetime, BeforeValidator(timestamp)]


class BatchCreate(RequestModel):
    batch_number: BatchNumber
    quantity: PositiveQuantity
    manufactured_date: DeliveryDate | None = None
    expiry_date: DeliveryDate | None = None


class ReceiptItemCreate(RequestModel):
    purchase_order_item_id: UUID
    batches: list[BatchCreate] = Field(min_length=1, max_length=20)


class ReceiptCreate(RequestModel):
    delivery_reference: DeliveryReference | None = None
    notes: Notes | None = None
    items: list[ReceiptItemCreate] = Field(min_length=1, max_length=50)

    @model_validator(mode="after")
    def validate_groups(self) -> Self:
        if len({item.purchase_order_item_id for item in self.items}) != len(self.items):
            raise ValueError("Use one group per purchase order item")
        if sum(len(item.batches) for item in self.items) > 100:
            raise ValueError("A receipt can contain at most 100 batches")
        return self


class InventoryDetailQuery(RequestModel):
    include_inactive_store: bool = False


class ReceiptDetailQuery(InventoryDetailQuery):
    limit: int = Field(default=20, ge=1, le=100)
    offset: int = Field(default=0, ge=0, le=9223372036854775807)


class InventoryQuery(PageQuery):
    order: Literal["asc", "desc"] = "desc"
    include_inactive_store: bool = False
    purchase_order_id: UUID | None = None


class ReceivedQuery(InventoryQuery):
    received_from: Timestamp | None = None
    received_to: Timestamp | None = None

    @model_validator(mode="after")
    def validate_range(self) -> Self:
        if self.received_from and self.received_to and self.received_from >= self.received_to:
            raise ValueError("Timestamp range must be increasing")
        return self


class ReceiptsQuery(ReceivedQuery):
    sort: Literal["received_at"] = "received_at"


class BatchFilters(InventoryQuery):
    receipt_id: UUID | None = None
    product_id: UUID | None = None


class BatchesQuery(ReceivedQuery, BatchFilters):
    sort: Literal["received_at", "expiry_date", "batch_number"] = "received_at"
    store_product_id: UUID | None = None
    status: BatchStatus | None = None
    expiry_from: DeliveryDate | None = None
    expiry_to: DeliveryDate | None = None

    @model_validator(mode="after")
    def validate_expiry_range(self) -> Self:
        if self.expiry_from and self.expiry_to and self.expiry_from > self.expiry_to:
            raise ValueError("Expiry range is reversed")
        return self


class MovementsQuery(BatchFilters):
    sort: Literal["occurred_at"] = "occurred_at"
    batch_id: UUID | None = None
    movement_type: Literal["RECEIVE"] | None = None
    occurred_from: Timestamp | None = None
    occurred_to: Timestamp | None = None

    @model_validator(mode="after")
    def validate_range(self) -> Self:
        if self.occurred_from and self.occurred_to and self.occurred_from >= self.occurred_to:
            raise ValueError("Timestamp range must be increasing")
        return self


class InventoryRecord(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    organization_id: UUID
    store_id: UUID
    created_at: datetime


class ReceiptResponse(InventoryRecord):
    purchase_order_id: UUID
    supplier_id: UUID
    received_by: UUID
    received_at: datetime
    delivery_reference: str | None
    notes: str | None
    currency_code: str
    order_status_after: Literal["partially_received", "received"]
    batch_count: int


class AcceptedBatch(InventoryRecord):
    store_product_id: UUID
    purchase_order_id: UUID
    purchase_order_item_id: UUID
    receipt_id: UUID
    batch_number: str
    initial_quantity: Decimal
    unit_cost: Decimal
    manufactured_date: date | None
    expiry_date: date | None
    received_at: datetime

    @field_serializer("initial_quantity", when_used="json")
    def quantity_text(self, value: Decimal) -> str:
        return format(value, ".3f")

    @field_serializer("unit_cost", when_used="json")
    def price_text(self, value: Decimal) -> str:
        return format(value, ".4f")


class ReceiptAccepted(ReceiptResponse):
    batches: list[AcceptedBatch]


class BatchResponse(AcceptedBatch):
    current_quantity: Decimal
    updated_at: datetime
    status: BatchStatus
    is_expired: bool

    @field_serializer("current_quantity", when_used="json")
    def current_text(self, value: Decimal) -> str:
        return format(value, ".3f")


class ReceiptDetail(ReceiptResponse):
    batches: Page[BatchResponse]


class MovementResponse(InventoryRecord):
    batch_id: UUID
    movement_type: Literal["RECEIVE"]
    quantity_delta: Decimal
    performed_by: UUID
    notes: str | None
    occurred_at: datetime

    @field_serializer("quantity_delta", when_used="json")
    def delta_text(self, value: Decimal) -> str:
        return format(value, ".3f")
