from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal, localcontext
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import (
    BaseModel,
    BeforeValidator,
    Field,
    PlainSerializer,
    StringConstraints,
    model_validator,
)

from app.schemas.catalogue import RequestModel
from app.schemas.procurement import DeliveryDate
from app.schemas.waste import WasteReason


def fixed(value: Decimal, places: int) -> str:
    with localcontext() as context:
        context.prec = max(100, value.adjusted() + places + 2)
        return format(value.quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP), "f")


Money = Annotated[Decimal, PlainSerializer(lambda value: fixed(value, 4), return_type=str)]
Quantity = Annotated[Decimal, PlainSerializer(lambda value: fixed(value, 3), return_type=str)]
Origin = Literal["purchase_order", "documented", "estimated"]
Granularity = Literal["day", "week"]
CostStatus = Literal["compatible", "incompatible", "incomplete"]
Currency = Annotated[str, StringConstraints(pattern=r"^[A-Z]{3}$")]


def query_bool(value: object) -> bool:
    if value is True or value == "true":
        return True
    if value is False or value == "false":
        return False
    raise ValueError("Expected true or false")


QueryBool = Annotated[bool, BeforeValidator(query_bool)]


class PeriodQuery(RequestModel):
    start_date: DeliveryDate | None = None
    end_date: DeliveryDate | None = None

    @model_validator(mode="after")
    def paired_dates(self) -> Self:
        if (self.start_date is None) != (self.end_date is None):
            raise ValueError("Supply both reporting dates")
        return self


class StoreQuery(PeriodQuery):
    include_inactive_store: QueryBool = False


class OrganizationQuery(PeriodQuery):
    include_inactive_stores: QueryBool = False


class OverviewQuery(StoreQuery):
    window_days: int = Field(default=7, ge=0, le=90)


class WasteTrendQuery(StoreQuery):
    granularity: Granularity = "day"


class WasteProductQuery(StoreQuery):
    acquisition_currency_code: Currency
    limit: int = Field(default=20, ge=1, le=100)
    offset: int = Field(default=0, ge=0, le=10_000)


class Period(BaseModel):
    start_date: date
    end_date: date
    timezone: str
    includes_partial_day: bool


class Report(BaseModel):
    reference_at: datetime
    period: Period


class Bucket(BaseModel):
    start_date: date
    end_date: date
    is_partial: bool


class UnitQuantity(BaseModel):
    unit: str
    quantity: Quantity


class OriginCost(BaseModel):
    acquisition_cost_origin: Origin
    amount: Money


class CurrencyCost(BaseModel):
    acquisition_currency_code: str
    amount: Money
    by_provenance: list[OriginCost]
    has_estimated_acquisition_cost: bool


class SellingCurrency(BaseModel):
    selling_currency_code: str
    transaction_count: int
    discounted_transaction_count: int
    revenue: Money
    list_price_value: Money
    discount_amount: Money
    discount_rate_percent: Money | None
    average_transaction_value: Money | None
    cogs_by_currency: list[CurrencyCost]
    gross_profit: Money | None
    gross_profit_margin_percent: Money | None
    cost_currency_status: CostStatus
    has_estimated_acquisition_cost: bool


class SalesMetrics(BaseModel):
    transaction_count: int
    discounted_transaction_count: int
    quantity_sold_by_unit: list[UnitQuantity]
    by_selling_currency: list[SellingCurrency]


class WasteMetrics(BaseModel):
    waste_record_count: int
    waste_quantity_by_unit: list[UnitQuantity]
    waste_acquisition_cost_by_currency: list[CurrencyCost]


class StockValues(BaseModel):
    physical_acquisition_value: Money
    sellable_acquisition_value: Money
    expired_acquisition_value: Money
    quarantined_acquisition_value: Money
    near_expiry_acquisition_value: Money


class StockOrigin(StockValues):
    acquisition_cost_origin: Origin


class StockCurrency(StockValues):
    acquisition_currency_code: str
    by_provenance: list[StockOrigin]
    has_estimated_acquisition_cost: bool


class InventorySnapshot(BaseModel):
    reference_at: datetime
    local_date: date
    window_days: int
    positive_stock_batch_count: int
    expired_batch_count: int
    near_expiry_batch_count: int
    out_of_stock_listing_count: int
    low_stock_listing_count: int
    acquisition_value_by_currency: list[StockCurrency]


class OrganizationOverview(Report):
    sales: SalesMetrics
    waste: WasteMetrics


class StoreOverview(OrganizationOverview):
    inventory_snapshot: InventorySnapshot | None


class SalesBucket(Bucket, SalesMetrics):
    pass


class WasteBucket(Bucket, WasteMetrics):
    pass


class DailySales(Report):
    buckets: list[SalesBucket]


class WasteTrends(Report):
    granularity: Granularity
    buckets: list[WasteBucket]


class WasteReasonRow(WasteMetrics):
    reason: WasteReason


class WasteByReason(Report):
    items: list[WasteReasonRow]


class WasteProduct(BaseModel):
    product_id: UUID
    sku: str
    product_name: str
    unit: str
    waste_record_count_all_currencies: int
    waste_quantity_all_currencies: Quantity
    sold_quantity_all_currencies: Quantity
    acquisition_currency_code: str
    ranked_currency_waste_cost: Money
    by_provenance: list[OriginCost]
    has_estimated_acquisition_cost: bool
    recorded_waste_outflow_share_percent: Money | None


class WasteByProduct(Report):
    items: list[WasteProduct]
    total: int
    limit: int
    offset: int
