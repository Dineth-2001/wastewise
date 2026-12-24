"""Generate reproducible synthetic daily sales observations."""

import math
import random
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date, timedelta

from wastewise_ml.contracts import identifier

WEEKDAY_MULTIPLIERS = (
    0.85,
    0.90,
    0.95,
    1.00,
    1.15,
    1.40,
    1.25,
)


@dataclass(frozen=True)
class ProductConfig:
    product_id: str
    base_sales: int

    def __post_init__(self) -> None:
        identifier(self.product_id)

        if type(self.base_sales) is not int or self.base_sales < 0:
            raise ValueError("Base sales must be a non-negative integer")


@dataclass(frozen=True)
class StoreConfig:
    store_id: str
    sales_multiplier: float

    def __post_init__(self) -> None:
        identifier(self.store_id)

        if not math.isfinite(self.sales_multiplier) or self.sales_multiplier <= 0:
            raise ValueError("Store multiplier must be finite and positive")


@dataclass(frozen=True)
class SimulationConfig:
    start_date: date
    num_days: int = 90
    noise_ratio: float = 0.15
    seed: int = 42

    def __post_init__(self) -> None:
        if type(self.start_date) is not date:
            raise ValueError("Start date must be a calendar date")

        if type(self.num_days) is not int or self.num_days <= 0:
            raise ValueError("Number of days must be a positive integer")

        if self.num_days - 1 > (date.max - self.start_date).days:
            raise ValueError("Simulation date range is too large")

        if not math.isfinite(self.noise_ratio) or self.noise_ratio < 0:
            raise ValueError("Noise ratio must be finite and non-negative")

        if type(self.seed) is not int:
            raise ValueError("Seed must be an integer")


DEFAULT_PRODUCTS = (
    ProductConfig("bread", 40),
    ProductConfig("milk", 50),
    ProductConfig("yogurt", 25),
    ProductConfig("banana", 35),
    ProductConfig("egg", 45),
    ProductConfig("cheese", 12),
    ProductConfig("apple", 30),
    ProductConfig("orange", 28),
    ProductConfig("tomato", 25),
    ProductConfig("carrot", 20),
    ProductConfig("potato", 35),
    ProductConfig("lettuce", 15),
    ProductConfig("cucumber", 18),
    ProductConfig("chicken", 22),
    ProductConfig("fish", 15),
    ProductConfig("butter", 10),
    ProductConfig("cake", 8),
    ProductConfig("muffin", 16),
    ProductConfig("sandwich", 24),
    ProductConfig("strawberry", 14),
)

DEFAULT_STORES = (
    StoreConfig("store-001", 1.0),
    StoreConfig("store-002", 0.8),
)


def simulate_daily_sales(
    product: ProductConfig,
    store: StoreConfig,
    observation_date: date,
    noise_ratio: float,
    rng: random.Random,
) -> int:
    base_sales = product.base_sales * store.sales_multiplier

    seasonal_multiplier = WEEKDAY_MULTIPLIERS[observation_date.weekday()]

    expected_sales = base_sales * seasonal_multiplier

    noise = rng.gauss(
        0,
        base_sales * noise_ratio,
    )

    return max(0, round(expected_sales + noise))


def generate_daily_sales(
    stores: tuple[StoreConfig, ...],
    products: tuple[ProductConfig, ...],
    config: SimulationConfig,
) -> Iterator[dict[str, object]]:
    """Yield ordered synthetic daily sales observations."""

    if not stores or not products:
        raise ValueError("At least one store and product are required")

    if len({store.store_id for store in stores}) != len(stores):
        raise ValueError("Duplicate store identifiers")

    if len({product.product_id for product in products}) != len(products):
        raise ValueError("Duplicate product identifiers")

    rng = random.Random(config.seed)

    ordered_stores = sorted(
        stores,
        key=lambda store: store.store_id,
    )

    ordered_products = sorted(
        products,
        key=lambda product: product.product_id,
    )

    for store in ordered_stores:
        for product in ordered_products:
            for day_index in range(config.num_days):
                observation_date = config.start_date + timedelta(days=day_index)

                quantity = simulate_daily_sales(
                    product=product,
                    store=store,
                    observation_date=observation_date,
                    noise_ratio=config.noise_ratio,
                    rng=rng,
                )

                yield {
                    "source_store_id": store.store_id,
                    "source_product_id": product.product_id,
                    "observation_date": observation_date.isoformat(),
                    "sales_quantity": str(quantity),
                    "quantity_unit": "each",
                    "observation_status": "recorded",
                }
