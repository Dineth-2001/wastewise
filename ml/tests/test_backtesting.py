from datetime import date, timedelta

import pytest

from wastewise_ml.evaluation.backtesting import (
    BacktestConfig,
    backtest_history,
    backtest_model,
    summarize_backtest,
)
from wastewise_ml.forecasting.contracts import (
    SalesHistory,
    SalesObservation,
)
from wastewise_ml.forecasting.naive import NaiveForecaster


@pytest.fixture
def history() -> SalesHistory:
    start = date(2026, 1, 1)

    return SalesHistory(
        store_id="store-001",
        product_id="bread",
        quantity_unit="each",
        observations=tuple(
            SalesObservation(
                observation_date=start + timedelta(days=i),
                quantity=float(i + 1),
            )
            for i in range(90)
        ),
    )


def test_prediction_count(history: SalesHistory) -> None:
    predictions = backtest_history(
        NaiveForecaster(),
        history,
        BacktestConfig(),
    )

    assert len(predictions) == 42


def test_forecast_origins(history: SalesHistory) -> None:
    predictions = backtest_history(
        NaiveForecaster(),
        history,
        BacktestConfig(),
    )

    origins = {record.forecast_origin for record in predictions}

    assert origins == {
        date(2026, 2, 17),
        date(2026, 3, 3),
        date(2026, 3, 17),
    }


def test_no_future_data_leakage(
    history: SalesHistory,
) -> None:
    predictions = backtest_history(
        NaiveForecaster(),
        history,
        BacktestConfig(),
    )

    expected = {
        1: 48.0,
        2: 62.0,
        3: 76.0,
    }

    for record in predictions:
        assert record.predicted_quantity == expected[record.fold]
        assert record.forecast_date > record.forecast_origin

        assert record.forecast_date == (
            record.forecast_origin + timedelta(days=record.horizon_step)
        )


def test_backtest_metrics(history: SalesHistory) -> None:
    predictions = backtest_history(
        NaiveForecaster(),
        history,
        BacktestConfig(),
    )

    metrics = summarize_backtest(predictions)

    assert metrics.count == 42
    assert metrics.mae == pytest.approx(7.5)
    assert metrics.bias == pytest.approx(-7.5)


def test_multiple_histories(history: SalesHistory) -> None:
    second_history = SalesHistory(
        store_id="store-002",
        product_id=history.product_id,
        quantity_unit=history.quantity_unit,
        observations=history.observations,
    )

    predictions = backtest_model(
        NaiveForecaster(),
        (history, second_history),
        BacktestConfig(),
    )

    assert len(predictions) == 84


def test_insufficient_history(history: SalesHistory) -> None:
    with pytest.raises(ValueError):
        backtest_history(
            NaiveForecaster(),
            history,
            BacktestConfig(horizon=30, folds=3),
        )


@pytest.mark.parametrize("horizon", [0, -1])
def test_invalid_horizon(horizon: int) -> None:
    with pytest.raises(ValueError):
        BacktestConfig(horizon=horizon)


@pytest.mark.parametrize("folds", [0, -1])
def test_invalid_folds(folds: int) -> None:
    with pytest.raises(ValueError):
        BacktestConfig(folds=folds)
