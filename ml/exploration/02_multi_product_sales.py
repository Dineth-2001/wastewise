# %% Generate synthetic observations

from collections import defaultdict
from datetime import date

from wastewise_ml.contracts import daily_sale
from wastewise_ml.synthetic.sales import (
    DEFAULT_PRODUCTS,
    DEFAULT_STORES,
    SimulationConfig,
    generate_daily_sales,
)

config = SimulationConfig(
    start_date=date(2026, 1, 1),
    num_days=90,
    noise_ratio=0.15,
    seed=42,
)

rows = list(
    generate_daily_sales(
        stores=DEFAULT_STORES,
        products=DEFAULT_PRODUCTS,
        config=config,
    )
)

print("Total observations:", len(rows))
print("First observation:", rows[0])
print("Last observation:", rows[-1])

# %% Validate observations
validated_rows = [daily_sale(row) for row in rows]

print("Validated observations:", len(validated_rows))

print(validated_rows[0])

# %% Check dataset ordering

keys = [observation.key for observation in validated_rows]

print("Correct ordering:", keys == sorted(keys))

print(
    "Unique observations:",
    len(keys) == len(set(keys)),
)

# %% Check reproducibility

second_run = list(
    generate_daily_sales(
        stores=DEFAULT_STORES,
        products=DEFAULT_PRODUCTS,
        config=config,
    )
)

print("Reproducible:", rows == second_run)

# %% Compare sales

store_totals: dict[str, int] = defaultdict(int)
product_totals: dict[str, int] = defaultdict(int)

for observation in validated_rows:
    quantity = observation.sales_quantity

    if quantity is not None:
        store_totals[observation.source_store_id] += int(quantity)

        product_totals[observation.source_product_id] += int(quantity)

print("Sales by store:")

for store_id, total in store_totals.items():
    print(store_id, total)

print("\nSales by product:")

for product_id, total in sorted(
    product_totals.items(),
    key=lambda item: item[1],
    reverse=True,
):
    print(product_id, total)
