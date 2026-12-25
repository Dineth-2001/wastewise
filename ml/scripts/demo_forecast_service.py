"""Run inference with seven illustrative observations and no dataset dependencies."""

from datetime import date, timedelta

from wastewise_ml.forecasting import ForecastService, SalesHistory, SalesObservation


def main() -> None:
    first_day = date(2026, 1, 1)
    history = SalesHistory(
        store_id="demo-store",
        product_id="demo-bread",
        quantity_unit="each",
        observations=tuple(
            SalesObservation(first_day + timedelta(days=offset), float(quantity))
            for offset, quantity in enumerate((15, 16, 20, 22, 0, 13, 14))
        ),
    )
    result = ForecastService().predict(history)
    print(f"{result.model_name} from {result.forecast_origin} ({result.quantity_unit})")
    for prediction in result.predictions:
        print(prediction.forecast_date, prediction.predicted_quantity)


if __name__ == "__main__":
    main()
