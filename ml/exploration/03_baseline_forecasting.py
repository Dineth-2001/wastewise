# %% Imports

from pathlib import Path

import matplotlib.pyplot as plt

from wastewise_ml.forecasting.contracts import Forecaster
from wastewise_ml.forecasting.history import load_sales_histories
from wastewise_ml.forecasting.moving_average import MovingAverageForecaster
from wastewise_ml.forecasting.naive import NaiveForecaster
from wastewise_ml.forecasting.seasonal_naive import SeasonalNaiveForecaster
from wastewise_ml.paths import DatasetIdentity

# %% Load dataset

PROJECT_ROOT = Path(r"D:\Projects\wastewise")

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
print("Observations per history:", len(histories[0].observations))

# %% Load dataset

PROJECT_ROOT = Path(r"D:\Projects\wastewise")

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
print("Observations per history:", len(histories[0].observations))

# %% Select a product and store

history = next(
    history
    for history in histories
    if history.store_id == "store-001" and history.product_id == "bread"
)

print("Store:", history.store_id)
print("Product:", history.product_id)
print("Last observation date:", history.last_date)

print("\nLast seven observations:")

for observation in history.observations[-7:]:
    print(
        observation.observation_date,
        observation.quantity,
    )

# %% Generate forecasts

models: tuple[Forecaster, ...] = (
    NaiveForecaster(),
    MovingAverageForecaster(window=7),
    SeasonalNaiveForecaster(season_length=7),
)

HORIZON = 14

results = [model.predict(history, HORIZON) for model in models]

for result in results:
    print("\nModel:", result.model_name)

    for prediction in result.predictions:
        print(
            prediction.forecast_date,
            round(prediction.predicted_quantity, 2),
        )

    print(
        "Total predicted sales:",
        round(result.total_quantity, 2),
    )
# %% Visualize forecasts

recent_history = history.observations[-28:]

plt.figure(figsize=(14, 6))

plt.plot(
    [observation.observation_date for observation in recent_history],
    [observation.quantity for observation in recent_history],
    label="Historical sales",
    color="black",
    marker="o",
    markersize=3,
)

for result in results:
    plt.plot(
        [prediction.forecast_date for prediction in result.predictions],
        [prediction.predicted_quantity for prediction in result.predictions],
        label=result.model_name,
        linestyle="--",
        marker="o",
        markersize=3,
    )

plt.axvline(
    history.last_date,
    linestyle=":",
    color="gray",
    label="Forecast origin",
)

plt.title("Bread Sales Forecast — Store 001")
plt.xlabel("Date")
plt.ylabel("Sales quantity")

plt.legend()
plt.grid(alpha=0.3)
plt.tight_layout()
plt.show()

# %%
