from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, BeforeValidator, Field, PlainSerializer

from app.schemas.analytics import Currency, Money, Origin, Quantity, fixed
from app.schemas.catalogue import Unit
from app.schemas.forecasts import ForecastQuery, HistoryCoverage, UnavailableReason, integer_query
from app.services.expiry_simulation import Outcome

Classification = Literal["already_expired", "quarantined", "sellable"]
ProjectionUnavailableReason = UnavailableReason | Literal["inventory_scope_too_large"]
Percent = Annotated[Decimal, PlainSerializer(lambda value: fixed(value, 2), return_type=str)]


class ProjectionQuery(ForecastQuery):
    batch_limit: Annotated[int, BeforeValidator(integer_query)] = Field(50, ge=1, le=200)
    batch_offset: Annotated[int, BeforeValidator(integer_query)] = Field(0, ge=0, le=10_000)


class Window(BaseModel):
    start_date: date
    end_date_exclusive: date


class ProjectionForecast(BaseModel):
    model_name: str
    target: Literal["recorded_sales"] = "recorded_sales"
    origin: date | None
    history: HistoryCoverage


class CurrentDay(BaseModel):
    recorded_sales: Quantity
    has_recorded_sales: bool
    sales_capture: Literal["unverified"] = "unverified"
    whole_day_forecast: Quantity | None = None
    remaining_forecast: Quantity | None = None


class CurrencyExposure(BaseModel):
    currency: Currency
    amount: Money
    by_origin: dict[Origin, Money]
    has_estimated_acquisition_cost: bool


class InventorySnapshot(BaseModel):
    positive_batch_count: int
    physical_quantity: Quantity
    sellable_quantity: Quantity
    already_expired_quantity: Quantity
    quarantined_quantity: Quantity
    already_expired_cost_by_currency: list[CurrencyExposure]


class AcquisitionCost(BaseModel):
    currency: Currency
    unit_cost: Money
    origin: Origin


class BatchProjection(BaseModel):
    projected_sold_quantity: Quantity
    projected_expiry_waste_quantity: Quantity
    remaining_quantity: Quantity
    outcome: Outcome


class BatchDetail(BaseModel):
    batch_id: UUID
    status: Literal["available", "quarantined"]
    classification: Classification
    expiry_date: date | None
    received_at: datetime
    starting_quantity: Quantity
    acquisition_cost: AcquisitionCost
    projection: BatchProjection | None


class BatchPage(BaseModel):
    limit: int
    offset: int
    total: int
    items: list[BatchDetail]
    details_available: bool


class DailyProjection(BaseModel):
    local_date: date
    whole_day_forecast_quantity: Quantity
    effective_forecast_quantity: Quantity
    projected_sold_quantity: Quantity
    projected_expiry_waste_quantity: Quantity
    unfulfilled_forecast_quantity: Quantity
    remaining_sellable_quantity: Quantity


class ProjectionTotals(BaseModel):
    effective_forecast_quantity: Quantity
    projected_sold_quantity: Quantity
    projected_expiry_waste_quantity: Quantity
    unfulfilled_forecast_quantity: Quantity
    remaining_sellable_quantity: Quantity
    remaining_future_expiry_quantity: Quantity
    remaining_non_expiring_quantity: Quantity
    projected_waste_share_percent: Percent | None
    projected_expiry_cost_by_currency: list[CurrencyExposure]


class ProjectionMetadata(BaseModel):
    store_id: UUID
    store_product_id: UUID
    product_id: UUID
    reference_at: datetime
    timezone: str
    quantity_unit: Unit
    horizon: int
    window: Window
    current_day: CurrentDay
    inventory: InventorySnapshot
    assumptions: tuple[Literal["no_future_stock_changes"], Literal["no_demand_interventions"]] = (
        "no_future_stock_changes",
        "no_demand_interventions",
    )


class AvailableProjection(ProjectionMetadata):
    status: Literal["available"] = "available"
    unavailable_reason: None = None
    forecast: ProjectionForecast
    projection: ProjectionTotals
    daily: list[DailyProjection]
    batches: BatchPage


class UnavailableProjection(ProjectionMetadata):
    status: Literal["unavailable"] = "unavailable"
    unavailable_reason: ProjectionUnavailableReason
    forecast: ProjectionForecast | None
    projection: None = None
    daily: tuple[()] = ()
    batches: BatchPage


ProjectionResponse = Annotated[
    AvailableProjection | UnavailableProjection, Field(discriminator="status")
]
