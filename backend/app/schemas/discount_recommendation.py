from datetime import date, datetime
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import BaseModel, Field, model_validator

from app.schemas.analytics import Currency, Money, Origin, Quantity
from app.schemas.catalogue import RequestModel, Unit
from app.schemas.waste_projection import Percent, ProjectionUnavailableReason, Window
from app.services.discount_policy import Decision, FloorStatus, Reason

MAX_RISK_BATCHES = 20
MAX_EXPOSURE_GROUPS = 10


class DiscountQuery(RequestModel):
    """The MVP policy has no request parameters."""


class Forecast(BaseModel):
    model: str
    target: Literal["recorded_sales"] = "recorded_sales"
    origin: date | None
    history_start: date
    history_end_exclusive: date
    observed_days: int
    missing_dates: list[date] = Field(max_length=7)


class CurrentDay(BaseModel):
    recorded_sales: Quantity
    has_recorded_sales: bool
    whole_day_forecast: Quantity | None = None
    remaining_forecast: Quantity | None = None


class Inventory(BaseModel):
    positive_batches: int
    physical: Quantity
    sellable: Quantity
    already_expired: Quantity
    quarantined: Quantity


class Pricing(BaseModel):
    currency: Currency
    list_price: Money
    floor_status: FloorStatus | None = None
    cost_floor: Money | None = None
    cost_origins: tuple[Origin, ...] = ()
    tier_percent: Percent | None = None


class Baseline(BaseModel):
    effective_demand: Quantity
    sold_today: Quantity
    sold: Quantity
    unfulfilled: Quantity
    ending_sellable: Quantity
    ending_dated: Quantity
    revenue: Money
    cogs: Money | None
    gross_profit: Money | None


class BatchRisk(BaseModel):
    batch_id: UUID
    expiry_date: date
    starting_quantity: Quantity
    projected_waste: Quantity


class Exposure(BaseModel):
    currency: Currency
    amount: Money
    by_origin: dict[Origin, Money]


class Risk(BaseModel):
    first_expiry_date: date | None
    quantity: Quantity
    share_percent: Percent | None
    batch_count: int
    batches: list[BatchRisk] = Field(max_length=MAX_RISK_BATCHES)
    expiry_cost_group_count: int
    expiry_cost_groups: list[Exposure] = Field(max_length=MAX_EXPOSURE_GROUPS)


class Intervention(BaseModel):
    start_at: datetime
    end_date_exclusive: date


class Target(BaseModel):
    sell_by_date_inclusive: date
    additional_sales_today: Quantity
    operational_additional_sales_today: Quantity
    percent_of_remaining_forecast: Percent | None
    replay_quantity_basis: Literal["analytical_target"] = "analytical_target"


class BreakEven(BaseModel):
    total: Quantity
    additional: Quantity
    operational_total: Quantity
    operational_additional: Quantity
    inventory_feasible: bool


class Scenario(Baseline):
    kind: Literal["zero_uplift", "required_sales_target"]
    additional_demand_today: Quantity
    additional_fulfilled_sales_today: Quantity
    net_additional_fulfilled_sales: Quantity
    avoided_projected_expiry_waste: Quantity
    expiry_waste: Quantity
    expiry_cost_exposure: Money


class Recommendation(BaseModel):
    scope: Literal["listing_wide"] = "listing_wide"
    intervention: Intervention
    unit_price: Money
    effective_discount_percent: Percent
    target: Target
    baseline_revenue_sacrifice: Money
    revenue_break_even_today: BreakEven
    scenarios: tuple[Scenario, Scenario]


class Metadata(BaseModel):
    organization_id: UUID
    store_id: UUID
    store_product_id: UUID
    product_id: UUID
    reference_at: datetime
    timezone: str
    unit: Unit
    assessment: Window
    current_day: CurrentDay
    inventory: Inventory
    pricing: Pricing
    assumptions: tuple[str, ...] = (
        "no_future_stock_changes",
        "unverified_sales_capture",
        "possible_stockout_censoring",
        "no_discount_response_estimate",
    )
    warnings: tuple[str, ...] = ()


class AvailableDiscount(Metadata):
    status: Literal["available"] = "available"
    decision: Decision
    reason: Reason
    forecast: Forecast
    baseline: Baseline
    risk: Risk
    recommendation: Recommendation | None = None

    @model_validator(mode="after")
    def recommendation_matches_decision(self) -> Self:
        if (self.decision == "recommended") != (self.recommendation is not None):
            raise ValueError("Recommendation must match the markdown decision")
        return self


class UnavailableDiscount(Metadata):
    status: Literal["unavailable"] = "unavailable"
    decision: None = None
    reason: ProjectionUnavailableReason
    forecast: Forecast | None = None
    baseline: None = None
    risk: None = None
    recommendation: None = None


DiscountResponse = Annotated[AvailableDiscount | UnavailableDiscount, Field(discriminator="status")]
