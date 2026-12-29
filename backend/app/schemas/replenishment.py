from datetime import date, datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, Field

from app.schemas.analytics import Currency, Money, Quantity
from app.schemas.catalogue import RequestModel, Unit
from app.schemas.waste_projection import CurrentDay, InventorySnapshot, ProjectionForecast, Window
from app.services.replenishment_policy import COVERAGE_DAYS, HORIZON, REVIEW_DAYS, Decision


class RecommendationQuery(RequestModel):
    """The MVP policy is fixed. Reject unknown request parameters."""


class Scope(BaseModel):
    store_id: UUID
    store_product_id: UUID
    product_id: UUID


class Planning(Window):
    horizon: int = HORIZON
    review_days: int = REVIEW_DAYS
    coverage_days: int = COVERAGE_DAYS


class InventoryPolicy(BaseModel):
    reorder_point: Quantity
    safety_stock: Quantity
    max_stock: Quantity | None
    perishable: bool
    default_shelf_life_days: int | None


class ScheduledSupply(BaseModel):
    date: date
    currency: Currency
    quantity: Quantity


class ExcludedSupply(BaseModel):
    reason: str
    currency: Currency
    quantity: Quantity
    line_count: int


class IncomingSupply(BaseModel):
    scheduled: list[ScheduledSupply]
    excluded: list[ExcludedSupply]


class Baseline(BaseModel):
    starting_sellable_quantity: Quantity
    received_quantity: Quantity
    effective_forecast_quantity: Quantity
    projected_sold_quantity: Quantity
    projected_expiry_waste_quantity: Quantity
    unfulfilled_forecast_quantity: Quantity
    remaining_sellable_quantity: Quantity
    first_shortage: date | None
    review_signals: list[str]


class SupplierTerms(BaseModel):
    supplier_id: UUID
    supplier_name: str
    supplier_term_id: UUID
    lead_time_days: int
    minimum: Quantity
    increment: Quantity
    unit_cost: Money
    currency: Currency


class Coverage(BaseModel):
    pre_delivery_unfulfilled: Quantity
    coverage_unfulfilled: Quantity
    coverage_ending_sellable: Quantity
    safety_stock_deficit: Quantity
    horizon_unfulfilled: Quantity
    expiry_waste: Quantity
    additional_expiry_waste: Quantity
    unresolved_new_dated_stock: Quantity


class SupplierEvaluation(BaseModel):
    terms: SupplierTerms
    delivery_date: date | None
    coverage_end_exclusive: date | None
    baseline: Coverage | None
    raw_requirement: Quantity | None
    arrival_sellable: Quantity | None
    arrival_headroom: Quantity | None
    quantity: Quantity | None
    assumed_expiry_date: date | None
    estimated_total: Money | None
    outcomes: Coverage | None
    reasons: tuple[str, ...]
    warnings: tuple[str, ...]


class RecommendationMetadata(BaseModel):
    scope: Scope
    reference_at: datetime
    timezone: str
    quantity_unit: Unit
    planning: Planning
    policy: InventoryPolicy
    forecast: ProjectionForecast | None = None
    today: CurrentDay
    inventory: InventorySnapshot
    incoming: IncomingSupply | None = None
    baseline: Baseline | None = None
    alternatives: list[SupplierEvaluation] = Field(default_factory=list)
    reasons: tuple[str, ...]
    warnings: list[str]
    assumptions: tuple[str, ...] = (
        "recorded_sales_are_forecast_target",
        "current_day_capture_unverified",
        "no_unscheduled_stock_changes",
        "calendar_day_lead_time",
    )


class AvailableRecommendation(RecommendationMetadata):
    status: Literal["available"] = "available"
    decision: Decision
    recommendation: SupplierEvaluation | None


class UnavailableRecommendation(RecommendationMetadata):
    status: Literal["unavailable"] = "unavailable"
    decision: None = None
    recommendation: None = None


RecommendationResponse = Annotated[
    AvailableRecommendation | UnavailableRecommendation, Field(discriminator="status")
]
