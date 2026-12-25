import math

import pytest

from wastewise_ml.evaluation.metrics import calculate_metrics


def test_perfect_predictions() -> None:
    result = calculate_metrics(
        actual=[10.0, 20.0, 30.0],
        predicted=[10.0, 20.0, 30.0],
    )

    assert result.count == 3
    assert result.mae == 0
    assert result.rmse == 0
    assert result.wape == 0
    assert result.bias == 0


def test_known_metric_values() -> None:
    result = calculate_metrics(
        actual=[10.0, 20.0, 30.0],
        predicted=[12.0, 18.0, 36.0],
    )

    assert result.mae == pytest.approx(10 / 3)
    assert result.rmse == pytest.approx(math.sqrt(44 / 3))
    assert result.wape == pytest.approx(100 * 10 / 60)
    assert result.bias == pytest.approx(2.0)


def test_negative_bias() -> None:
    result = calculate_metrics(
        actual=[10.0, 20.0],
        predicted=[5.0, 15.0],
    )

    assert result.bias == -5.0


def test_zero_actual_sales() -> None:
    result = calculate_metrics(
        actual=[0.0, 0.0],
        predicted=[5.0, 5.0],
    )

    assert result.wape is None
    assert result.mae == 5.0
    assert result.bias == 5.0


def test_empty_observations() -> None:
    with pytest.raises(ValueError):
        calculate_metrics([], [])


def test_mismatched_lengths() -> None:
    with pytest.raises(ValueError):
        calculate_metrics([10.0], [10.0, 20.0])


@pytest.mark.parametrize(
    "value",
    [-1.0, float("nan"), float("inf")],
)
def test_invalid_quantities(value: float) -> None:
    with pytest.raises(ValueError):
        calculate_metrics([value], [10.0])

    with pytest.raises(ValueError):
        calculate_metrics([10.0], [value])
