"""Stable inference entry point for daily sales forecasting."""

import math
from datetime import date, timedelta

from wastewise_ml.contracts import identifier

from .contracts import DailyForecast, Forecaster, ForecastResult, SalesHistory, validate_horizon
from .seasonal_naive import SeasonalNaiveForecaster

MIN_HORIZON = 1
MAX_HORIZON = 14
DEFAULT_HORIZON = MAX_HORIZON


def validate_forecast_horizon(horizon: int) -> None:
    if type(horizon) is not int or not MIN_HORIZON <= horizon <= MAX_HORIZON:
        raise ValueError("Forecast horizon must be an integer from 1 to 14")


class ForecastService:
    def __init__(self, model: Forecaster | None = None) -> None:
        self._model = SeasonalNaiveForecaster(season_length=7) if model is None else model
        self._model_name = identifier(self._model.name)

    @property
    def model_name(self) -> str:
        return self._model_name

    def predict(self, history: SalesHistory, horizon: int = DEFAULT_HORIZON) -> ForecastResult:
        validate_forecast_horizon(horizon)
        validate_horizon(history, horizon)
        result = self._model.predict(history, horizon)
        if (
            not isinstance(result, ForecastResult)
            or result.model_name != self.model_name
            or result.store_id != history.store_id
            or result.product_id != history.product_id
            or result.quantity_unit != history.quantity_unit
            or type(result.forecast_origin) is not date
            or result.forecast_origin != history.last_date
            or not isinstance(result.predictions, tuple)
            or len(result.predictions) != horizon
        ):
            raise ValueError("Invalid forecast result metadata")
        for offset, prediction in enumerate(result.predictions, start=1):
            if (
                not isinstance(prediction, DailyForecast)
                or type(prediction.forecast_date) is not date
                or prediction.forecast_date != history.last_date + timedelta(days=offset)
                or type(prediction.predicted_quantity) not in (int, float)
                or not math.isfinite(prediction.predicted_quantity)
                or prediction.predicted_quantity < 0
            ):
                raise ValueError("Invalid daily prediction")
        return result
