from datetime import date, datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, BeforeValidator, Field
from wastewise_ml.forecasting import DEFAULT_HORIZON, MAX_HORIZON, MIN_HORIZON

from app.schemas.analytics import Quantity
from app.schemas.catalogue import RequestModel, Unit

UnavailableReason = Literal[
    "insufficient_history", "incomplete_history", "unsupported_quantity_precision"
]


def integer_query(value: object) -> object:
    if type(value) is int or (isinstance(value, str) and value.isascii() and value.isdecimal()):
        return value
    raise ValueError("Expected an integer horizon")


class ForecastQuery(RequestModel):
    horizon: Annotated[int, BeforeValidator(integer_query)] = Field(
        DEFAULT_HORIZON, ge=MIN_HORIZON, le=MAX_HORIZON
    )


class HistoryCoverage(BaseModel):
    timezone: str
    start_date: date
    end_date_exclusive: date
    coverage_basis: Literal["recorded_transactions"] = "recorded_transactions"
    completeness: Literal["unverified"] = "unverified"
    days_with_observations: int
    missing_dates: list[date]


class Prediction(BaseModel):
    forecast_date: date
    predicted_quantity: Quantity


class ForecastMetadata(BaseModel):
    store_id: UUID
    store_product_id: UUID
    product_id: UUID
    forecast_target: Literal["recorded_sales"] = "recorded_sales"
    model_name: str
    reference_at: datetime
    horizon: int
    quantity_unit: Unit
    history: HistoryCoverage


class AvailableForecast(ForecastMetadata):
    status: Literal["available"] = "available"
    unavailable_reason: None = None
    forecast_origin: date
    predictions: list[Prediction]


class UnavailableForecast(ForecastMetadata):
    status: Literal["unavailable"] = "unavailable"
    unavailable_reason: UnavailableReason
    forecast_origin: None = None
    predictions: tuple[()] = ()


ForecastResponse = Annotated[AvailableForecast | UnavailableForecast, Field(discriminator="status")]
