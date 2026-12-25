"""Chronological backtesting for daily sales forecasters."""

from dataclasses import dataclass, replace
from datetime import date

from wastewise_ml.forecasting.contracts import (
    Forecaster,
    SalesHistory,
)

from .metrics import ForecastMetrics, calculate_metrics


@dataclass(frozen=True)
class BacktestConfig:
    horizon: int = 14
    folds: int = 3

    def __post_init__(self) -> None:
        if type(self.horizon) is not int or self.horizon <= 0:
            raise ValueError("Horizon must be a positive integer")

        if type(self.folds) is not int or self.folds <= 0:
            raise ValueError("Folds must be a positive integer")


@dataclass(frozen=True)
class BacktestPrediction:
    store_id: str
    product_id: str
    quantity_unit: str
    model_name: str
    fold: int
    forecast_origin: date
    forecast_date: date
    horizon_step: int
    actual_quantity: float
    predicted_quantity: float


def backtest_history(
    model: Forecaster,
    history: SalesHistory,
    config: BacktestConfig,
) -> tuple[BacktestPrediction, ...]:
    observations = history.observations

    total_days = len(observations)

    initial_history_size = total_days - config.folds * config.horizon

    if initial_history_size <= 0:
        raise ValueError("Insufficient observations for backtesting")

    records: list[BacktestPrediction] = []

    for fold_index in range(config.folds):
        train_end = initial_history_size + fold_index * config.horizon

        test_end = train_end + config.horizon

        training_history = replace(
            history,
            observations=observations[:train_end],
        )

        test_observations = observations[train_end:test_end]

        result = model.predict(
            training_history,
            config.horizon,
        )

        if (
            result.forecast_origin != training_history.last_date
            or result.store_id != history.store_id
            or result.product_id != history.product_id
            or result.quantity_unit != history.quantity_unit
            or result.model_name != model.name
        ):
            raise ValueError("Forecast metadata mismatch")

        for step, (actual, prediction) in enumerate(
            zip(
                test_observations,
                result.predictions,
                strict=True,
            ),
            start=1,
        ):
            if actual.observation_date != prediction.forecast_date:
                raise ValueError("Forecast date does not match actual date")

            records.append(
                BacktestPrediction(
                    store_id=history.store_id,
                    product_id=history.product_id,
                    quantity_unit=history.quantity_unit,
                    model_name=result.model_name,
                    fold=fold_index + 1,
                    forecast_origin=result.forecast_origin,
                    forecast_date=prediction.forecast_date,
                    horizon_step=step,
                    actual_quantity=actual.quantity,
                    predicted_quantity=(prediction.predicted_quantity),
                )
            )

    return tuple(records)


def backtest_model(
    model: Forecaster,
    histories: tuple[SalesHistory, ...],
    config: BacktestConfig,
) -> tuple[BacktestPrediction, ...]:
    if not histories:
        raise ValueError("No histories provided")

    records: list[BacktestPrediction] = []

    for history in histories:
        records.extend(
            backtest_history(
                model=model,
                history=history,
                config=config,
            )
        )

    return tuple(records)


def summarize_backtest(
    predictions: tuple[BacktestPrediction, ...],
) -> ForecastMetrics:
    if len({record.model_name for record in predictions}) > 1:
        raise ValueError("Cannot combine different models")

    if len({record.quantity_unit for record in predictions}) > 1:
        raise ValueError("Cannot combine different quantity units")

    return calculate_metrics(
        actual=[record.actual_quantity for record in predictions],
        predicted=[record.predicted_quantity for record in predictions],
    )
