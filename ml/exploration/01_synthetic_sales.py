# %% Imports

import random
from datetime import date, timedelta
from statistics import mean, stdev

import matplotlib.pyplot as plt

# %% Configuration

START_DATE = date(2026, 1, 1)
NUM_DAYS = 90

BASE_SALES = 40
NOISE_RATIO = 0.15
RANDOM_SEED = 42

WEEKDAY_MULTIPLIERS = (
    0.85,  # Monday
    0.90,  # Tuesday
    0.95,  # Wednesday
    1.00,  # Thursday
    1.15,  # Friday
    1.40,  # Saturday
    1.25,  # Sunday
)

# %% Generate synthetic sales

rng = random.Random(RANDOM_SEED)

dates: list[date] = []
sales: list[int] = []

for day_index in range(NUM_DAYS):
    current_date = START_DATE + timedelta(days=day_index)

    weekday = current_date.weekday()

    expected_sales = BASE_SALES * WEEKDAY_MULTIPLIERS[weekday]

    noise = rng.gauss(
        0,
        BASE_SALES * NOISE_RATIO,
    )

    daily_sales = max(
        0,
        round(expected_sales + noise),
    )

    dates.append(current_date)
    sales.append(daily_sales)

# %% Inspect observations

for current_date, quantity in zip(
    dates[:10],
    sales[:10],
    strict=True,
):
    print(
        current_date,
        current_date.strftime("%A"),
        quantity,
    )

# %% Descriptive statistics

print("Number of observations:", len(sales))
print("Total sales:", sum(sales))
print("Average daily sales:", round(mean(sales), 2))
print("Minimum daily sales:", min(sales))
print("Maximum daily sales:", max(sales))
print("Standard deviation:", round(stdev(sales), 2))

# %% Visualize sales

plt.figure(figsize=(14, 5))

plt.plot(
    dates,
    sales,
    marker="o",
    markersize=3,
    label="Simulated sales",
)

plt.title("Synthetic Daily Bread Sales")
plt.xlabel("Date")
plt.ylabel("Units sold")

plt.legend()
plt.grid(alpha=0.3)
plt.tight_layout()
plt.show()

# %% Analyze weekly seasonality

weekday_sales: dict[int, list[int]] = {day: [] for day in range(7)}

for current_date, quantity in zip(
    dates,
    sales,
    strict=True,
):
    weekday_sales[current_date.weekday()].append(quantity)

weekday_names = [
    "Mon",
    "Tue",
    "Wed",
    "Thu",
    "Fri",
    "Sat",
    "Sun",
]

weekday_averages = [mean(weekday_sales[day]) for day in range(7)]

plt.figure(figsize=(9, 4))
plt.bar(weekday_names, weekday_averages)

plt.title("Average Sales by Weekday")
plt.xlabel("Day of week")
plt.ylabel("Average units sold")

plt.tight_layout()
plt.show()
