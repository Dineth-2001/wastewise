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
    StrictInt,
    field_serializer,
    model_validator,
)

from app.schemas.catalogue import (
    Name,
    Page,
    PageQuery,
    Patch,
    Price,
    Quantity,
    RequestModel,
    StatusQuery,
    TextValue,
    Unit,
    trimmed,
)


def email(value: str) -> str:
    value = trimmed(value)
    if not re.fullmatch(r"[^@\s\x00-\x1f\x7f]+@[^@\s\x00-\x1f\x7f]+\.[^@\s\x00-\x1f\x7f]+", value):
        raise ValueError("Expected one contact email address")
    return value


def iso_date(value: object) -> date:
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        raise ValueError("Expected YYYY-MM-DD")
    return date.fromisoformat(value)


Email = Annotated[str, AfterValidator(email), Field(max_length=255)]
Phone = Annotated[str, AfterValidator(trimmed), Field(min_length=1, max_length=50)]
PositiveQuantity = Annotated[Quantity, Field(gt=0)]
LeadTime = Annotated[StrictInt, Field(ge=0, le=2147483647)]
DeliveryDate = Annotated[date, BeforeValidator(iso_date)]
OrderStatus = Literal["draft", "ordered", "partially_received", "received", "cancelled"]


class SupplierCreate(RequestModel):
    name: Name
    email: Email | None = None
    phone: Phone | None = None
    address: TextValue | None = None


class SupplierPatch(Patch):
    nullable_fields = frozenset({"email", "phone", "address"})
    name: Name | None = None
    email: Email | None = None
    phone: Phone | None = None
    address: TextValue | None = None


class TermsCreate(RequestModel):
    product_id: UUID
    unit_cost: Price
    lead_time_days: LeadTime
    minimum_order_quantity: PositiveQuantity
    order_multiple: PositiveQuantity


class TermsPatch(Patch):
    unit_cost: Price | None = None
    lead_time_days: LeadTime | None = None
    minimum_order_quantity: PositiveQuantity | None = None
    order_multiple: PositiveQuantity | None = None


class OrderCreate(RequestModel):
    supplier_id: UUID
    expected_delivery_date: DeliveryDate | None = None


class OrderPatch(Patch):
    nullable_fields = frozenset({"expected_delivery_date"})
    expected_delivery_date: DeliveryDate | None = None


class ItemCreate(RequestModel):
    store_product_id: UUID
    ordered_quantity: PositiveQuantity
    expected_unit_cost: Price | None = None


class ItemPatch(Patch):
    ordered_quantity: PositiveQuantity | None = None
    accept_unit_cost: Price | None = None


class SuppliersQuery(StatusQuery):
    sort: Literal["name", "created_at"] = "name"


class TermsQuery(StatusQuery):
    sort: Literal["sku", "unit_cost", "lead_time_days"] = "sku"
    product_id: UUID | None = None


class EligibleSuppliersQuery(PageQuery):
    sort: Literal["name"] = "name"


class EligibleProductsQuery(PageQuery):
    sort: Literal["sku", "unit_cost", "lead_time_days"] = "sku"
    product_id: UUID | None = None


class OrdersQuery(PageQuery):
    order: Literal["asc", "desc"] = "desc"
    sort: Literal["created_at", "order_number", "ordered_at", "expected_delivery_date"] = (
        "created_at"
    )
    status: OrderStatus | None = None
    supplier_id: UUID | None = None
    delivery_from: DeliveryDate | None = None
    delivery_to: DeliveryDate | None = None
    include_inactive_store: bool = False

    @model_validator(mode="after")
    def ordered_dates(self) -> Self:
        if self.delivery_from and self.delivery_to and self.delivery_from > self.delivery_to:
            raise ValueError("Delivery range is reversed")
        return self


class OrderDetailQuery(RequestModel):
    limit: int = Field(default=20, ge=1, le=100)
    offset: int = Field(default=0, ge=0, le=9223372036854775807)
    include_inactive_store: bool = False


class Record(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    created_at: datetime
    updated_at: datetime


class SupplierResponse(Record):
    organization_id: UUID
    name: str
    email: str | None
    phone: str | None
    address: str | None
    is_active: bool


class PurchasingTerms(BaseModel):
    unit_cost: Decimal
    lead_time_days: int
    minimum_order_quantity: Decimal
    order_multiple: Decimal

    @field_serializer("unit_cost", when_used="json")
    def price_text(self, value: Decimal) -> str:
        return format(value, ".4f")

    @field_serializer("minimum_order_quantity", "order_multiple", when_used="json")
    def quantity_text(self, value: Decimal) -> str:
        return format(value, ".3f")


class TermsResponse(Record, PurchasingTerms):
    organization_id: UUID
    supplier_id: UUID
    product_id: UUID
    is_active: bool
    is_eligible: bool


class EligibleSupplier(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    name: str


class EligibleProduct(PurchasingTerms):
    supplier_product_id: UUID
    store_product_id: UUID
    product_id: UUID
    sku: str
    name: str
    unit_of_measure: Unit


class OrderResponse(Record):
    organization_id: UUID
    store_id: UUID
    supplier_id: UUID
    created_by: UUID
    order_number: str
    status: OrderStatus
    currency_code: str
    ordered_at: datetime | None
    cancelled_at: datetime | None
    expected_delivery_date: date | None
    item_count: int
    total: Decimal

    @field_serializer("total", when_used="json")
    def total_text(self, value: Decimal) -> str:
        return format(value, ".4f")


class ItemResponse(Record):
    organization_id: UUID
    store_id: UUID
    supplier_id: UUID
    purchase_order_id: UUID
    store_product_id: UUID
    product_id: UUID
    supplier_product_id: UUID
    ordered_quantity: Decimal
    unit_cost: Decimal
    minimum_order_quantity_snapshot: Decimal | None
    order_multiple_snapshot: Decimal | None
    lead_time_days_snapshot: int | None

    @field_serializer("unit_cost", when_used="json")
    def price_text(self, value: Decimal) -> str:
        return format(value, ".4f")

    @field_serializer(
        "ordered_quantity",
        "minimum_order_quantity_snapshot",
        "order_multiple_snapshot",
        when_used="json",
    )
    def quantity_text(self, value: Decimal | None) -> str | None:
        return format(value, ".3f") if value is not None else None


class OrderItemProgress(ItemResponse):
    received_quantity: Decimal
    outstanding_quantity: Decimal

    @field_serializer("received_quantity", "outstanding_quantity", when_used="json")
    def progress_text(self, value: Decimal) -> str:
        return format(value, ".3f")


class OrderDetail(OrderResponse):
    items: Page[OrderItemProgress]
