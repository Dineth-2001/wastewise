from datetime import date

import pytest

from wastewise_ml.contracts import daily_sale
from wastewise_ml.synthetic.sales import (
    DEFAULT_PRODUCTS,
    DEFAULT_STORES,
    ProductConfig,
    SimulationConfig,
    StoreConfig,
    generate_daily_sales,
)


def test_observation_count() -> None:
    config = SimulationConfig(
        start_date=date(2026, 1, 1),
        num_days=10,
    )

    rows = list(
        generate_daily_sales(
            DEFAULT_STORES,
            DEFAULT_PRODUCTS,
            config,
        )
    )

    assert len(rows) == (len(DEFAULT_STORES) * len(DEFAULT_PRODUCTS) * config.num_days)


def test_reproducibility() -> None:
    config = SimulationConfig(
        start_date=date(2026, 1, 1),
    )

    first = list(
        generate_daily_sales(
            DEFAULT_STORES,
            DEFAULT_PRODUCTS,
            config,
        )
    )

    second = list(
        generate_daily_sales(
            DEFAULT_STORES,
            DEFAULT_PRODUCTS,
            config,
        )
    )

    assert first == second


def test_contract_and_ordering() -> None:
    config = SimulationConfig(
        start_date=date(2026, 1, 1),
        num_days=14,
    )

    observations = [
        daily_sale(row)
        for row in generate_daily_sales(
            DEFAULT_STORES,
            DEFAULT_PRODUCTS,
            config,
        )
    ]

    keys = [observation.key for observation in observations]

    assert keys == sorted(keys)
    assert len(keys) == len(set(keys))

    for observation in observations:
        assert observation.sales_quantity is not None
        assert observation.sales_quantity >= 0
        assert observation.quantity_unit == "each"
        assert observation.observation_status == "recorded"


@pytest.mark.parametrize("base_sales", [-1, -100])
def test_invalid_base_sales(base_sales: int) -> None:
    with pytest.raises(ValueError):
        ProductConfig("bread", base_sales)


@pytest.mark.parametrize(
    "multiplier",
    [0.0, -1.0, float("inf"), float("nan")],
)
def test_invalid_store_multiplier(multiplier: float) -> None:
    with pytest.raises(ValueError):
        StoreConfig("store-001", multiplier)


@pytest.mark.parametrize("num_days", [0, -1])
def test_invalid_num_days(num_days: int) -> None:
    with pytest.raises(ValueError):
        SimulationConfig(
            start_date=date(2026, 1, 1),
            num_days=num_days,
        )


@pytest.mark.parametrize(
    "noise_ratio",
    [-0.1, float("inf"), float("nan")],
)
def test_invalid_noise_ratio(noise_ratio: float) -> None:
    with pytest.raises(ValueError):
        SimulationConfig(
            start_date=date(2026, 1, 1),
            noise_ratio=noise_ratio,
        )


def test_duplicate_products() -> None:
    products = (
        ProductConfig("bread", 40),
        ProductConfig("bread", 50),
    )

    config = SimulationConfig(start_date=date(2026, 1, 1))

    with pytest.raises(ValueError, match="Duplicate product"):
        list(
            generate_daily_sales(
                DEFAULT_STORES,
                products,
                config,
            )
        )


def test_duplicate_stores() -> None:
    stores = (
        StoreConfig("store-001", 1.0),
        StoreConfig("store-001", 0.8),
    )

    config = SimulationConfig(start_date=date(2026, 1, 1))

    with pytest.raises(ValueError, match="Duplicate store"):
        list(
            generate_daily_sales(
                stores,
                DEFAULT_PRODUCTS,
                config,
            )
        )
