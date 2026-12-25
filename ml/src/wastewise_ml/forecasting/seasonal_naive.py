"""Seasonal naive daily sales forecasting."""

from datetime import timedelta

from .contracts import (
    DailyForecast,
    ForecastResult,
    SalesHistory,
    validate_horizon,
)


class SeasonalNaiveForecaster:
    def __init__(self, season_length: int = 7) -> None:
        if type(season_length) is not int or season_length <= 0:
            raise ValueError("Season length must be a positive integer")

        self.season_length = season_length

    @property
    def name(self) -> str:
        return f"seasonal_naive_{self.season_length}"

    def predict(
        self,
        history: SalesHistory,
        horizon: int,
    ) -> ForecastResult:
        validate_horizon(history, horizon)

        if len(history.observations) < self.season_length:
            raise ValueError("Insufficient history for seasonal naive")

        last_season = history.observations[-self.season_length :]

        predictions = tuple(
            DailyForecast(
                forecast_date=(history.last_date + timedelta(days=step)),
                predicted_quantity=last_season[(step - 1) % self.season_length].quantity,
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
