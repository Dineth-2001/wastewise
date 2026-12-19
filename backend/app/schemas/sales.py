from datetime import datetime
from decimal import Decimal
from typing import Literal, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_serializer, model_validator

from app.schemas.catalogue import PageQuery, Price, RequestModel
from app.schemas.inventory import CostOrigin, DeliveryReference, Timestamp
from app.schemas.procurement import PositiveQuantity

MAX_ITEMS = 50
MAX_ALLOCATIONS = 200


class SaleItemCreate(RequestModel):
    store_product_id: UUID
    quantity: PositiveQuantity
    expected_list_price: Price
    unit_selling_price: Price | None = None

    @property
    def actual_price(self) -> Decimal:
        return (
            self.expected_list_price if self.unit_selling_price is None else self.unit_selling_price
        )


class SaleCreate(RequestModel):
    external_reference: DeliveryReference | None = None
    items: list[SaleItemCreate] = Field(min_length=1, max_length=MAX_ITEMS)

    @model_validator(mode="after")
    def distinct_listings(self) -> Self:
        if len({item.store_product_id for item in self.items}) != len(self.items):
            raise ValueError("Use one sale item per store-product listing")
        return self


class SaleQuery(PageQuery):
    sort: Literal["sold_at"] = "sold_at"
    order: Literal["asc", "desc"] = "desc"
    include_inactive_store: bool = False
    transaction_number: str | None = Field(default=None, pattern=r"^[Ss][Aa][Ll]-[0-9A-Fa-f]{32}$")
    sold_from: Timestamp | None = None
    sold_to: Timestamp | None = None
    store_product_id: UUID | None = None
    product_id: UUID | None = None
    recorded_by: UUID | None = None

    @model_validator(mode="after")
    def valid_range(self) -> Self:
        if (
            self.sold_from is not None
            and self.sold_to is not None
            and self.sold_from >= self.sold_to
        ):
            raise ValueError("Timestamp range must be increasing")
        return self


class SaleDetailQuery(RequestModel):
    include_inactive_store: bool = False


class HistoricalRecord(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    created_at: datetime


class AllocationResponse(HistoricalRecord):
    batch_id: UUID
    allocation_sequence: int
    quantity: Decimal
    unit_acquisition_cost: Decimal
    acquisition_currency_code: str
    acquisition_cost_origin: CostOrigin

    @field_serializer("quantity")
    def quantity_text(self, value: Decimal) -> str:
        return format(value, ".3f")

    @field_serializer("unit_acquisition_cost")
    def cost_text(self, value: Decimal) -> str:
        return format(value, ".4f")


class SaleItemResponse(HistoricalRecord):
    store_product_id: UUID
    quantity: Decimal
    unit_list_price: Decimal
    unit_selling_price: Decimal
    allocations: list[AllocationResponse]

    @field_serializer("quantity")
    def quantity_text(self, value: Decimal) -> str:
        return format(value, ".3f")

    @field_serializer("unit_list_price", "unit_selling_price")
    def price_text(self, value: Decimal) -> str:
        return format(value, ".4f")


class CurrencyCost(BaseModel):
    currency_code: str
    amount: Decimal

    @field_serializer("amount")
    def amount_text(self, value: Decimal) -> str:
        return format(value, ".4f")


class SaleSummary(HistoricalRecord):
    organization_id: UUID
    store_id: UUID
    recorded_by: UUID
    transaction_number: str
    external_reference: str | None
    currency_code: str
    sold_at: datetime
    item_count: int
    revenue: Decimal
    list_price_value: Decimal
    discount_amount: Decimal
    cogs_by_currency: list[CurrencyCost]
    cost_currency_status: Literal["compatible", "incompatible"]
    gross_profit: Decimal | None
    gross_profit_margin_percent: Decimal | None

    @field_serializer(
        "revenue",
        "list_price_value",
        "discount_amount",
        "gross_profit",
        "gross_profit_margin_percent",
    )
    def financial_text(self, value: Decimal | None) -> str | None:
        return None if value is None else format(value, ".4f")


class SaleDetail(SaleSummary):
    items: list[SaleItemResponse]
