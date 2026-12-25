from datetime import date
from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.schemas.forecasts import ForecastQuery, Prediction
from app.services.forecasts import inference_quantity


@pytest.mark.parametrize("raw", ["0", "0.001", "12.375", "99999999999.999", "4398046511104.001"])
def test_exact_at_the_published_scale(raw: str) -> None:
    value = Decimal(raw)
    assert inference_quantity(value) == float(value)


@pytest.mark.parametrize("raw", ["17592186044416.001", "1e400", "1.0001"])
def test_rejects_material_precision_loss(raw: str) -> None:
    assert inference_quantity(Decimal(raw)) is None


def test_prediction_serialization_rounds_half_up() -> None:
    prediction = Prediction(forecast_date=date(2026, 1, 1), predicted_quantity=Decimal("1.2345"))
    assert prediction.model_dump(mode="json")["predicted_quantity"] == "1.235"


@pytest.mark.parametrize("horizon", ["1.0", "1e0", "0", "15", True, " 1"])
def test_invalid_horizons(horizon: object) -> None:
    with pytest.raises(ValidationError):
        ForecastQuery.model_validate({"horizon": horizon})
