"""Moving average daily sales forecasting."""

from datetime import timedelta
from statistics import mean

from .contracts import (
    DailyForecast,
    ForecastResult,
    SalesHistory,
    validate_horizon,
)


class MovingAverageForecaster:
    def __init__(self, window: int = 7) -> None:
        if type(window) is not int or window <= 0:
            raise ValueError("Window must be a positive integer")

        self.window = window

    @property
    def name(self) -> str:
        return f"moving_average_{self.window}"

    def predict(
        self,
        history: SalesHistory,
        horizon: int,
    ) -> ForecastResult:
        validate_horizon(history, horizon)

        if len(history.observations) < self.window:
            raise ValueError("Insufficient history for moving average")

        recent_observations = history.observations[-self.window :]

        average_quantity = mean(observation.quantity for observation in recent_observations)

        predictions = tuple(
            DailyForecast(
                forecast_date=(history.last_date + timedelta(days=step)),
                predicted_quantity=average_quantity,
            )
            for step in range(1, horizon + 1)
        )

        return ForecastResult(
            store_id=history.store_id,
            product_id=history.product_id,
            quantity_unit=history.quantity_unit,
            model_name=self.name,
            forecast_origin=history.last_date,
            predictions=predictions,
        )
