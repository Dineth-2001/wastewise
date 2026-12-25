# %% Imports

from pathlib import Path

import matplotlib.pyplot as plt

from wastewise_ml.evaluation.backtesting import (
    BacktestConfig,
    BacktestPrediction,
    backtest_model,
    summarize_backtest,
)
from wastewise_ml.evaluation.metrics import ForecastMetrics
from wastewise_ml.forecasting.contracts import Forecaster
from wastewise_ml.forecasting.history import load_sales_histories
from wastewise_ml.forecasting.moving_average import MovingAverageForecaster
from wastewise_ml.forecasting.naive import NaiveForecaster
from wastewise_ml.forecasting.seasonal_naive import SeasonalNaiveForecaster
from wastewise_ml.paths import DatasetIdentity

# %%
# %% Load dataset

PROJECT_ROOT = Path(__file__).resolve().parents[2]

identity = DatasetIdentity(
    stage="interim",
    source_id="wastewise-synthetic",
    dataset_id="mvp-daily-sales",
    version="v1",
)

histories = load_sales_histories(
    identity=identity,
    root=PROJECT_ROOT / "data",
)

print("Number of histories:", len(histories))
print(
    "Total observations:",
    sum(len(history.observations) for history in histories),
)
# %%
# %% Evaluation configuration

models: tuple[Forecaster, ...] = (
    NaiveForecaster(),
    MovingAverageForecaster(window=7),
    SeasonalNaiveForecaster(season_length=7),
)

config = BacktestConfig(
    horizon=14,
    folds=3,
)
# %%
# %% Run backtesting

all_predictions: dict[
    str,
    tuple[BacktestPrediction, ...],
] = {}

all_metrics: dict[str, ForecastMetrics] = {}

for model in models:
    predictions = backtest_model(
        model=model,
        histories=histories,
        config=config,
    )

    metrics = summarize_backtest(predictions)

    all_predictions[model.name] = predictions
    all_metrics[model.name] = metrics

    print(f"Completed: {model.name}")
    print(f"Predictions: {metrics.count}")
# %%
# %% Compare model performance

print(f"{'Model':<24}{'MAE':>10}{'RMSE':>10}{'WAPE (%)':>12}{'Bias':>10}")

print("-" * 66)

for name, metrics in all_metrics.items():
    wape = f"{metrics.wape:.2f}" if metrics.wape is not None else "N/A"

    print(f"{name:<24}{metrics.mae:>10.2f}{metrics.rmse:>10.2f}{wape:>12}{metrics.bias:>10.2f}")
# %%
# %% Visualize evaluation metrics

names = list(all_metrics)

fig, axes = plt.subplots(
    2,
    2,
    figsize=(12, 8),
)

axes[0, 0].bar(
    names,
    [all_metrics[name].mae for name in names],
)
axes[0, 0].set_title("Mean Absolute Error")

axes[0, 1].bar(
    names,
    [all_metrics[name].rmse for name in names],
)
axes[0, 1].set_title("Root Mean Squared Error")

wape_names = [name for name in names if all_metrics[name].wape is not None]

axes[1, 0].bar(
    wape_names,
    [value for name in wape_names if (value := all_metrics[name].wape) is not None],
)
axes[1, 0].set_title("WAPE (%)")

axes[1, 1].bar(
    names,
    [all_metrics[name].bias for name in names],
)
axes[1, 1].set_title("Forecast Bias")
axes[1, 1].axhline(0, color="black", linewidth=1)

for ax in axes.flat:
    ax.tick_params(axis="x", rotation=20)
    ax.grid(axis="y", alpha=0.3)

plt.tight_layout()
plt.show()
# %%
# %% Actual versus predicted sales

selected_store = "store-001"
selected_product = "bread"

plt.figure(figsize=(14, 6))

for model_name, predictions in all_predictions.items():
    selected = [
        prediction
        for prediction in predictions
        if prediction.store_id == selected_store and prediction.product_id == selected_product
    ]

    plt.plot(
        [record.forecast_date for record in selected],
        [record.predicted_quantity for record in selected],
        label=model_name,
        linestyle="--",
        marker="o",
        markersize=3,
    )

reference_predictions = all_predictions["naive"]

actual_records = [
    record
    for record in reference_predictions
    if record.store_id == selected_store and record.product_id == selected_product
]

plt.plot(
    [record.forecast_date for record in actual_records],
    [record.actual_quantity for record in actual_records],
    label="Actual sales",
    color="black",
    linewidth=2,
    marker="o",
    markersize=3,
)

plt.title("Backtesting — Bread at Store 001")
plt.xlabel("Date")
plt.ylabel("Sales quantity")

plt.legend()
plt.grid(alpha=0.3)
plt.tight_layout()
plt.show()
# %%
# %% Performance by forecast horizon

horizons = (1, 3, 7, 14)

for model_name, predictions in all_predictions.items():
    print(f"\nModel: {model_name}")

    for horizon in horizons:
        selected = tuple(
            prediction for prediction in predictions if prediction.horizon_step <= horizon
        )

        metrics = summarize_backtest(selected)

        wape = f"{metrics.wape:.2f}%" if metrics.wape is not None else "N/A"

        print(
            f"Horizon: {horizon:>2} days | "
            f"MAE: {metrics.mae:.2f} | "
            f"WAPE: {wape} | "
            f"Bias: {metrics.bias:.2f}"
        )
# %%
