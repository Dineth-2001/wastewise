"""Evaluation metrics for daily sales forecasting."""

import math
from collections.abc import Sequence
from dataclasses import dataclass


@dataclass(frozen=True)
class ForecastMetrics:
    count: int
    mae: float
    rmse: float
    wape: float | None
    bias: float


def calculate_metrics(
    actual: Sequence[float],
    predicted: Sequence[float],
) -> ForecastMetrics:
    if not actual:
        raise ValueError("Actual observations cannot be empty")

    if len(actual) != len(predicted):
        raise ValueError("Actual and predicted lengths must match")

    if any(not math.isfinite(value) or value < 0 for value in actual):
        raise ValueError("Invalid actual quantity")

    if any(not math.isfinite(value) or value < 0 for value in predicted):
        raise ValueError("Invalid predicted quantity")

    errors = [
        prediction - observation
        for observation, prediction in zip(
            actual,
            predicted,
            strict=True,
        )
    ]

    count = len(errors)

    absolute_error = sum(abs(error) for error in errors)

    squared_error = sum(error**2 for error in errors)

    actual_total = sum(actual)

    return ForecastMetrics(
        count=count,
        mae=absolute_error / count,
        rmse=math.sqrt(squared_error / count),
        wape=(absolute_error / actual_total * 100 if actual_total > 0 else None),
        bias=sum(errors) / count,
    )
