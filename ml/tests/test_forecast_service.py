from collections.abc import Callable
from dataclasses import replace
from datetime import date, timedelta

import pytest

from wastewise_ml.forecasting import (
    DailyForecast,
    ForecastResult,
    ForecastService,
    SalesHistory,
    SalesObservation,
)
from wastewise_ml.forecasting.seasonal_naive import SeasonalNaiveForecaster


@pytest.fixture
def history() -> SalesHistory:
    start = date(2026, 1, 1)
    return SalesHistory(
        "store",
        "product",
        "kg",
        tuple(
            SalesObservation(start + timedelta(days=offset), quantity)
            for offset, quantity in enumerate((0.0, 1.125, 2.0, 3.0, 4.0, 5.0, 6.0))
        ),
    )


def test_default_preserves_zero_dates_and_metadata(history: SalesHistory) -> None:
    result = ForecastService().predict(history)
    assert (result.model_name, result.store_id, result.product_id, result.quantity_unit) == (
        "seasonal_naive_7",
        "store",
        "product",
        "kg",
    )
    assert result.forecast_origin == history.last_date
    assert result.predictions == tuple(
        DailyForecast(history.last_date + timedelta(days=offset + 1), observation.quantity)
        for offset, observation in enumerate(history.observations * 2)
    )


@pytest.mark.parametrize("horizon", [0, -1, 15, True, 1.0, "1"])
def test_invalid_horizon(history: SalesHistory, horizon: int) -> None:
    with pytest.raises(ValueError, match="integer from 1 to 14"):
        ForecastService().predict(history, horizon)


def test_insufficient_history_does_not_fall_back(history: SalesHistory) -> None:
    with pytest.raises(ValueError, match="Insufficient history"):
        ForecastService().predict(replace(history, observations=history.observations[:6]), 1)


class InjectedModel:
    name = "injected"

    def __init__(self, transform: Callable[[ForecastResult], ForecastResult]) -> None:
        self.transform = transform

    def predict(self, history: SalesHistory, horizon: int) -> ForecastResult:
        result = SeasonalNaiveForecaster().predict(history, horizon)
        return self.transform(replace(result, model_name=self.name))


def test_injection(history: SalesHistory) -> None:
    service = ForecastService(InjectedModel(lambda result: result))
    assert service.model_name == service.predict(history, 1).model_name == "injected"


@pytest.mark.parametrize(
    "transform",
    [
        lambda result: replace(result, model_name="wrong"),
        lambda result: replace(result, store_id="wrong"),
        lambda result: replace(result, product_id="wrong"),
        lambda result: replace(result, quantity_unit="wrong"),
        lambda result: replace(result, forecast_origin=result.forecast_origin - timedelta(days=1)),
        lambda result: replace(result, predictions=result.predictions[:-1]),
        lambda result: replace(result, predictions=tuple(reversed(result.predictions))),
    ],
)
def test_rejects_invalid_output_metadata(
    history: SalesHistory, transform: Callable[[ForecastResult], ForecastResult]
) -> None:
    with pytest.raises(ValueError, match="Invalid"):
        ForecastService(InjectedModel(transform)).predict(history, 2)


@pytest.mark.parametrize("quantity", [float("nan"), float("inf"), -1.0, True])
def test_rechecks_predictions_from_injected_model(history: SalesHistory, quantity: float) -> None:
    def corrupt(result: ForecastResult) -> ForecastResult:
        object.__setattr__(result.predictions[0], "predicted_quantity", quantity)
        return result

    with pytest.raises(ValueError, match="Invalid daily prediction"):
        ForecastService(InjectedModel(corrupt)).predict(history, 1)
