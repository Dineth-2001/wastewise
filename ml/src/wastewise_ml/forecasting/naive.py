"""Naive daily sales forecasting."""

from datetime import timedelta

from .contracts import (
    DailyForecast,
    ForecastResult,
    SalesHistory,
    validate_horizon,
)


class NaiveForecaster:
    @property
    def name(self) -> str:
        return "naive"

    def predict(
        self,
        history: SalesHistory,
        horizon: int,
    ) -> ForecastResult:
        validate_horizon(history, horizon)

        last_quantity = history.observations[-1].quantity

        predictions = tuple(
            DailyForecast(
                forecast_date=(history.last_date + timedelta(days=step)),
                predicted_quantity=last_quantity,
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
