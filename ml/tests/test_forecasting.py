from datetime import date, timedelta

import pytest

from wastewise_ml.forecasting.contracts import (
    Forecaster,
    SalesHistory,
    SalesObservation,
)
from wastewise_ml.forecasting.moving_average import MovingAverageForecaster
from wastewise_ml.forecasting.naive import NaiveForecaster
from wastewise_ml.forecasting.seasonal_naive import SeasonalNaiveForecaster


@pytest.fixture
def history() -> SalesHistory:
    quantities = (20, 22, 19, 25, 30, 45, 35)
    start = date(2026, 1, 5)

    return SalesHistory(
        store_id="store-001",
        product_id="bread",
        quantity_unit="each",
        observations=tuple(
            SalesObservation(
                observation_date=start + timedelta(days=i),
                quantity=float(quantity),
            )
            for i, quantity in enumerate(quantities)
        ),
    )


def test_naive_forecast(history: SalesHistory) -> None:
    result = NaiveForecaster().predict(history, 14)

    assert len(result.predictions) == 14

    assert all(prediction.predicted_quantity == 35 for prediction in result.predictions)

    assert result.total_quantity == 490


def test_moving_average_forecast(
    history: SalesHistory,
) -> None:
    model = MovingAverageForecaster(window=7)

    result = model.predict(history, 14)

    assert all(
        prediction.predicted_quantity == pytest.approx(28.0) for prediction in result.predictions
    )

    assert result.total_quantity == pytest.approx(392.0)


def test_seasonal_naive_forecast(
    history: SalesHistory,
) -> None:
    model = SeasonalNaiveForecaster(season_length=7)

    result = model.predict(history, 14)

    expected = [20, 22, 19, 25, 30, 45, 35] * 2

    actual = [prediction.predicted_quantity for prediction in result.predictions]

    assert actual == expected


@pytest.mark.parametrize(
    "model",
    [
        NaiveForecaster(),
        MovingAverageForecaster(),
        SeasonalNaiveForecaster(),
    ],
)
def test_forecast_metadata(
    model: Forecaster,
    history: SalesHistory,
) -> None:
    result = model.predict(history, 14)

    assert result.store_id == history.store_id
    assert result.product_id == history.product_id
    assert result.quantity_unit == history.quantity_unit
    assert result.forecast_origin == history.last_date
    assert result.model_name == model.name

    assert len(result.predictions) == 14

    for step, prediction in enumerate(
        result.predictions,
        start=1,
    ):
        assert prediction.forecast_date == (history.last_date + timedelta(days=step))


@pytest.mark.parametrize(
    "model",
    [
        NaiveForecaster(),
        MovingAverageForecaster(),
        SeasonalNaiveForecaster(),
    ],
)
@pytest.mark.parametrize("horizon", [0, -1])
def test_invalid_horizon(
    model: Forecaster,
    history: SalesHistory,
    horizon: int,
) -> None:
    with pytest.raises(ValueError):
        model.predict(history, horizon)


def test_insufficient_moving_average_history(
    history: SalesHistory,
) -> None:
    model = MovingAverageForecaster(window=10)

    with pytest.raises(ValueError):
        model.predict(history, 14)


def test_insufficient_seasonal_history(
    history: SalesHistory,
) -> None:
    model = SeasonalNaiveForecaster(season_length=10)

    with pytest.raises(ValueError):
        model.predict(history, 14)


def test_missing_history_date() -> None:
    observations = (
        SalesObservation(date(2026, 1, 1), 20.0),
        SalesObservation(date(2026, 1, 3), 30.0),
    )

    with pytest.raises(ValueError, match="consecutive"):
        SalesHistory(
            store_id="store-001",
            product_id="bread",
            quantity_unit="each",
            observations=observations,
        )
