from decimal import Decimal, localcontext
from uuid import UUID

import pytest
from pydantic import ValidationError

from app.schemas.waste import WasteCreate
from app.services.waste import fingerprint, waste_cost

BATCH = str(UUID(int=1))


def test_canonical_waste_fingerprint() -> None:
    body = {"batch_id": BATCH, "quantity": "1", "reason": "damaged"}
    original = WasteCreate.model_validate(body)
    assert fingerprint(original) == fingerprint(
        WasteCreate.model_validate(body | {"quantity": "1.000", "notes": None})
    )
    assert fingerprint(original) != fingerprint(
        WasteCreate.model_validate(body | {"batch_id": str(UUID(int=2))})
    )
    assert fingerprint(WasteCreate.model_validate(body | {"notes": "  broken  "})) == fingerprint(
        WasteCreate.model_validate(body | {"notes": "broken"})
    )


@pytest.mark.parametrize("quantity", ["0", "-1", "1.0001", "NaN", "Infinity", "100000000000", 1])
def test_waste_quantity_requires_positive_bounded_decimal_string(quantity: object) -> None:
    with pytest.raises(ValidationError):
        WasteCreate.model_validate({"batch_id": BATCH, "quantity": quantity, "reason": "damaged"})


@pytest.mark.parametrize(
    "reason, notes",
    [
        ("quality_issue", None),
        ("other", None),
        ("expired", "   "),
        ("damaged", "x" * 2001),
        ("overordered", "actual damage"),
    ],
)
def test_waste_reason_and_notes_validation(reason: str, notes: str | None) -> None:
    with pytest.raises(ValidationError):
        WasteCreate.model_validate(
            {"batch_id": BATCH, "quantity": "1", "reason": reason, "notes": notes}
        )


def test_waste_cost_rounds_half_up_and_handles_maximums() -> None:
    assert waste_cost(Decimal("0.125"), Decimal("0.2004")) == Decimal("0.0251")
    with localcontext() as context:
        context.prec = 10
        assert waste_cost(Decimal("99999999999.999"), Decimal("9999999999.9999")) == Decimal(
            "999999999999980000000.0000"
        )
