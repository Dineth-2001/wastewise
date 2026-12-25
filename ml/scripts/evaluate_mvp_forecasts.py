"""Reproduce the baseline evaluation from a published synthetic dataset."""

import argparse
from pathlib import Path

from wastewise_ml.evaluation.backtesting import BacktestConfig, backtest_model, summarize_backtest
from wastewise_ml.forecasting import Forecaster
from wastewise_ml.forecasting.history import load_sales_histories
from wastewise_ml.forecasting.moving_average import MovingAverageForecaster
from wastewise_ml.forecasting.naive import NaiveForecaster
from wastewise_ml.forecasting.seasonal_naive import SeasonalNaiveForecaster
from wastewise_ml.paths import DatasetIdentity


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-root", type=Path, required=True)
    parser.add_argument("--version", default="v1")
    args = parser.parse_args()
    identity = DatasetIdentity("interim", "wastewise-synthetic", "mvp-daily-sales", args.version)
    histories = load_sales_histories(identity, args.data_root)
    models: tuple[Forecaster, ...] = (
        NaiveForecaster(),
        MovingAverageForecaster(window=7),
        SeasonalNaiveForecaster(season_length=7),
    )
    print(
        f"{len(histories)} series, {sum(len(history.observations) for history in histories)} rows"
    )
    print("model count MAE RMSE WAPE(%) bias WAPE(%)@1/3/7/14")
    for model in models:
        predictions = backtest_model(model, histories, BacktestConfig(horizon=14, folds=3))
        metrics = summarize_backtest(predictions)
        horizons = [
            summarize_backtest(tuple(row for row in predictions if row.horizon_step <= step)).wape
            for step in (1, 3, 7, 14)
        ]
        print(
            model.name,
            metrics.count,
            f"{metrics.mae:.2f}",
            f"{metrics.rmse:.2f}",
            format_wape(metrics.wape),
            f"{metrics.bias:+.2f}",
            "/".join(format_wape(value) for value in horizons),
        )


def format_wape(value: float | None) -> str:
    return "N/A" if value is None else f"{value:.2f}"


if __name__ == "__main__":
    main()
