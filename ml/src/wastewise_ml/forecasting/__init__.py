"""Public inference interfaces for daily sales forecasting."""

from .contracts import DailyForecast, Forecaster, ForecastResult, SalesHistory, SalesObservation
from .service import (
    DEFAULT_HORIZON,
    MAX_HORIZON,
    MIN_HORIZON,
    ForecastService,
    validate_forecast_horizon,
)

__all__ = [
    "DEFAULT_HORIZON",
    "MAX_HORIZON",
    "MIN_HORIZON",
    "DailyForecast",
    "ForecastResult",
    "ForecastService",
    "Forecaster",
    "SalesHistory",
    "SalesObservation",
    "validate_forecast_horizon",
]
