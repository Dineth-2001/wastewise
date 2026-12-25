"""Common contracts for daily sales forecasting."""

import math
from dataclasses import dataclass
from datetime import date, timedelta
from itertools import pairwise
from typing import Protocol

from wastewise_ml.contracts import UNITS, identifier


@dataclass(frozen=True)
class SalesObservation:
    observation_date: date
    quantity: float

    def __post_init__(self) -> None:
        if type(self.observation_date) is not date:
            raise ValueError("Expected a calendar date")

        if not math.isfinite(self.quantity) or self.quantity < 0:
            raise ValueError("Sales quantity must be finite and non-negative")


@dataclass(frozen=True)
class SalesHistory:
    store_id: str
    product_id: str
    quantity_unit: str
    observations: tuple[SalesObservation, ...]

    def __post_init__(self) -> None:
        identifier(self.store_id)
        identifier(self.product_id)

        if self.quantity_unit not in UNITS:
            raise ValueError("Invalid quantity unit")

        if not self.observations:
            raise ValueError("Sales history cannot be empty")

        for previous, current in pairwise(self.observations):
            expected_date = previous.observation_date + timedelta(days=1)

            if current.observation_date != expected_date:
                raise ValueError("Sales history must contain consecutive daily observations")

    @property
    def last_date(self) -> date:
        return self.observations[-1].observation_date


@dataclass(frozen=True)
class DailyForecast:
    forecast_date: date
    predicted_quantity: float

    def __post_init__(self) -> None:
        if type(self.forecast_date) is not date:
            raise ValueError("Expected a calendar date")

        if not math.isfinite(self.predicted_quantity) or self.predicted_quantity < 0:
            raise ValueError("Forecast quantity must be finite and non-negative")


@dataclass(frozen=True)
class ForecastResult:
    store_id: str
    product_id: str
    quantity_unit: str
    model_name: str
    forecast_origin: date
    predictions: tuple[DailyForecast, ...]

    @property
    def total_quantity(self) -> float:
        return sum(prediction.predicted_quantity for prediction in self.predictions)


class Forecaster(Protocol):
    @property
    def name(self) -> str: ...

    def predict(
        self,
        history: SalesHistory,
        horizon: int,
    ) -> ForecastResult: ...


def validate_horizon(
    history: SalesHistory,
    horizon: int,
) -> None:
    if type(horizon) is not int or horizon <= 0:
        raise ValueError("Forecast horizon must be a positive integer")

    if horizon > (date.max - history.last_date).days:
        raise ValueError("Forecast date range is too large")
