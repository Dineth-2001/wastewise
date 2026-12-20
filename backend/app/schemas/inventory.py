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

from app.schemas.catalogue import Page, PageQuery, Price, Quantity, RequestModel, quantity, trimmed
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
ReceiptSource = Literal["purchase_order", "opening_stock"]
CostOrigin = Literal["purchase_order", "documented", "estimated"]
MovementType = Literal["RECEIVE", "ADJUSTMENT_IN", "ADJUSTMENT_OUT", "SALE", "WASTE"]
AdjustmentReason = Literal[
    "stock_count_correction", "data_entry_error", "unexplained_discrepancy", "other"
]
QuarantineReason = Literal["quality_hold", "safety_hold", "inventory_review", "other"]
LifecycleOperation = Literal["quarantine", "release"]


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
    source_type: ReceiptSource | None = None
    sort: Literal["received_at"] = "received_at"


class BatchFilters(InventoryQuery):
    source_type: ReceiptSource | None = None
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
    movement_type: MovementType | None = None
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


class ReceiptFields(InventoryRecord):
    received_by: UUID
    received_at: datetime
    delivery_reference: str | None
    notes: str | None
    currency_code: str
    batch_count: int


class ReceiptResponse(ReceiptFields):
    purchase_order_id: UUID
    supplier_id: UUID
    order_status_after: Literal["partially_received", "received"]


class BatchFields(InventoryRecord):
    store_product_id: UUID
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


class AcceptedBatch(BatchFields):
    purchase_order_id: UUID
    purchase_order_item_id: UUID


class ReceiptAccepted(ReceiptResponse):
    batches: list[AcceptedBatch]


class InventoryReceiptResponse(ReceiptFields):
    source_type: ReceiptSource
    purchase_order_id: UUID | None
    supplier_id: UUID | None
    order_status_after: Literal["partially_received", "received"] | None


class BatchHistory(BatchFields):
    source_type: ReceiptSource
    acquisition_cost_origin: CostOrigin
    purchase_order_id: UUID | None
    purchase_order_item_id: UUID | None


class BatchResponse(BatchHistory):
    current_quantity: Decimal
    updated_at: datetime
    status: BatchStatus
    is_expired: bool

    @field_serializer("current_quantity", when_used="json")
    def current_text(self, value: Decimal) -> str:
        return format(value, ".3f")


class ReceiptDetail(InventoryReceiptResponse):
    batches: Page[BatchResponse]


class MovementResponse(InventoryRecord):
    batch_id: UUID
    sale_allocation_id: UUID | None
    movement_type: MovementType
    quantity_delta: Decimal
    performed_by: UUID
    notes: str | None
    occurred_at: datetime

    @field_serializer("quantity_delta", when_used="json")
    def delta_text(self, value: Decimal) -> str:
        return format(value, ".3f")

    reason: AdjustmentReason | None
    quantity_before: Decimal | None
    quantity_after: Decimal | None
    status_after: BatchStatus | None

    @field_serializer("quantity_before", "quantity_after", when_used="json")
    def balance_text(self, value: Decimal | None) -> str | None:
        return None if value is None else format(value, ".3f")


class OpeningBatchCreate(BatchCreate):
    unit_cost: Price
    cost_origin: Literal["documented", "estimated"]


class OpeningListingCreate(RequestModel):
    store_product_id: UUID
    batches: list[OpeningBatchCreate] = Field(min_length=1, max_length=20)


class OpeningStockCreate(RequestModel):
    delivery_reference: DeliveryReference | None = None
    notes: Notes
    items: list[OpeningListingCreate] = Field(min_length=1, max_length=50)

    @model_validator(mode="after")
    def validate_groups(self) -> Self:
        if len({item.store_product_id for item in self.items}) != len(self.items):
            raise ValueError("Use one group per store-product listing")
        if sum(len(item.batches) for item in self.items) > 100:
            raise ValueError("A receipt can contain at most 100 batches")
        return self


class OpeningStockAccepted(InventoryReceiptResponse):
    batches: list[BatchHistory]


def signed_quantity(value: object) -> Decimal:
    if isinstance(value, str) and value.startswith("-"):
        parsed = -quantity(value[1:])
    else:
        parsed = quantity(value)
    if not parsed:
        raise ValueError("Adjustment quantity must be nonzero")
    return parsed


class AdjustmentCreate(RequestModel):
    quantity_delta: Annotated[Decimal, BeforeValidator(signed_quantity, json_schema_input_type=str)]
    expected_current_quantity: Quantity
    reason: AdjustmentReason
    notes: Notes


class MovementHistoryResponse(MovementResponse):
    waste_record_id: UUID | None


class AdjustmentAccepted(MovementResponse):
    movement_type: Literal["ADJUSTMENT_IN", "ADJUSTMENT_OUT"]
    reason: AdjustmentReason
    quantity_before: Decimal
    quantity_after: Decimal
    status_after: BatchStatus


class QuarantineCreate(RequestModel):
    reason: QuarantineReason
    notes: Notes


class ReleaseCreate(RequestModel):
    reason: Literal["hold_resolved"]
    notes: Notes


class StatusHistoryQuery(ReceiptDetailQuery):
    pass


class StatusEventResponse(InventoryRecord):
    batch_id: UUID
    sequence: int
    previous_status: BatchStatus
    new_status: BatchStatus
    reason: QuarantineReason | Literal["hold_resolved", "zero_balance"]
    notes: str | None
    performed_by: UUID
    occurred_at: datetime


class LifecycleResponse(BaseModel):
    batch_id: UUID
    resulting_status: Literal["available", "quarantined"]
    changed: bool
    event: StatusEventResponse | None


class SummaryQuery(PageQuery):
    store_product_id: UUID | None = None
    product_id: UUID | None = None
    window_days: int = Field(default=7, ge=0, le=90)
    sort: Literal["product_name", "sku", "earliest_sellable_expiry_date"] = "product_name"


class ExpiringQuery(RequestModel):
    limit: int = Field(default=20, ge=1, le=100)
    offset: int = Field(default=0, ge=0, le=9223372036854775807)
    window_days: int = Field(default=7, ge=0, le=90)
    view: Literal["window", "expired", "non_expiring"] = "window"
    store_product_id: UUID | None = None
    product_id: UUID | None = None
    status: Literal["available", "quarantined"] | None = None


class InventoryValuation(BaseModel):
    currency_code: str
    inventory_value: Decimal
    sellable_inventory_value: Decimal
    expired_inventory_value: Decimal

    @field_serializer(
        "inventory_value", "sellable_inventory_value", "expired_inventory_value", when_used="json"
    )
    def money_text(self, value: Decimal) -> str:
        return format(value, ".4f")


class SummaryListing(BaseModel):
    store_product_id: UUID
    product_id: UUID
    product_name: str
    sku: str
    unit_of_measure: str
    operationally_eligible: bool
    physical_quantity: Decimal
    sellable_quantity: Decimal
    expired_quantity: Decimal
    quarantined_quantity: Decimal
    near_expiry_quantity: Decimal
    active_batch_count: int
    earliest_sellable_expiry_date: date | None
    valuations: list[InventoryValuation]

    @field_serializer(
        "physical_quantity",
        "sellable_quantity",
        "expired_quantity",
        "quarantined_quantity",
        "near_expiry_quantity",
        when_used="json",
    )
    def quantity_text(self, value: Decimal) -> str:
        return format(value, ".3f")


class ExpiringBatch(BaseModel):
    id: UUID
    store_product_id: UUID
    batch_number: str
    received_at: datetime
    expiry_date: date | None
    status: BatchStatus
    operationally_eligible: bool
    is_sellable: bool
    expiry_classification: Literal["expired", "expires_today", "near_expiry", "non_expiring"]
    days_until_expiry: int | None
    physical_quantity: Decimal
    acquisition_value: Decimal
    currency_code: str

    @field_serializer("physical_quantity", when_used="json")
    def quantity_text(self, value: Decimal) -> str:
        return format(value, ".3f")

    @field_serializer("acquisition_value", when_used="json")
    def value_text(self, value: Decimal) -> str:
        return format(value, ".4f")


class InventoryReport[Item](Page[Item]):
    reference_at: datetime
    local_date: date
    window_days: int


class ReconciliationQuery(RequestModel):
    limit: int = Field(default=20, ge=1, le=100)
    after_batch_id: UUID | None = None
    store_product_id: UUID | None = None
    batch_id: UUID | None = None
    mismatch_only: bool = False


class ReconciliationBatch(BaseModel):
    batch_id: UUID
    store_product_id: UUID
    cached_quantity: Decimal
    ledger_quantity: Decimal
    difference: Decimal
    opening_movement_count: int
    issues: list[
        Literal[
            "balance_mismatch", "missing_opening", "opening_quantity_mismatch", "invalid_lifecycle"
        ]
    ]

    @field_serializer("cached_quantity", "ledger_quantity", "difference", when_used="json")
    def quantity_text(self, value: Decimal) -> str:
        return format(value, ".3f")


class ReconciliationResponse(BaseModel):
    items: list[ReconciliationBatch]
    scanned_count: int
    next_after_batch_id: UUID | None
