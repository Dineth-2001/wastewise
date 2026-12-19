from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from pydantic import ValidationError

from app.models import Sale
from app.schemas.sales import SaleCreate
from app.services.sales import financial_summary, fingerprint


def test_sales_fingerprint_normalizes_item_order_and_price_defaults() -> None:
    first, second = [str(UUID(int=i)) for i in (1, 2)]
    original = SaleCreate.model_validate(
        {
            "external_reference": " Till 12 ",
            "items": [
                {"store_product_id": first, "quantity": "2", "expected_list_price": "1.2"},
                {
                    "store_product_id": second,
                    "quantity": "0.3",
                    "expected_list_price": "5",
                    "unit_selling_price": None,
                },
            ],
        }
    )
    equivalent = SaleCreate.model_validate(
        {
            "external_reference": "Till 12",
            "items": [
                {
                    "store_product_id": second,
                    "quantity": "0.300",
                    "expected_list_price": "5.0000",
                    "unit_selling_price": "5",
                },
                {
                    "store_product_id": first,
                    "quantity": "2.000",
                    "expected_list_price": "1.2000",
                    "unit_selling_price": "1.20",
                },
            ],
        }
    )
    assert fingerprint(original) == fingerprint(equivalent)
    changed = equivalent.model_copy(update={"external_reference": "Till 13"})
    assert fingerprint(original) != fingerprint(changed)


@pytest.mark.parametrize("quantity", ["0", "-1", "1.0001", "NaN", "Infinity", "100000000000"])
def test_invalid_sales_quantities(quantity: str) -> None:
    with pytest.raises(ValidationError):
        SaleCreate.model_validate(
            {
                "items": [
                    {
                        "store_product_id": str(uuid4()),
                        "quantity": quantity,
                        "expected_list_price": "3",
                    }
                ]
            }
        )


def test_gross_profit_and_margin_use_unrounded_totals() -> None:
    now = datetime.now(UTC)
    sale = Sale(
        id=uuid4(),
        organization_id=uuid4(),
        store_id=uuid4(),
        recorded_by=uuid4(),
        transaction_number="SAL-" + "0" * 32,
        sold_at=now,
        created_at=now,
        currency_code="LKR",
    )
    result = financial_summary(
        sale, 1, Decimal("0.10000"), Decimal("0.03335"), {"LKR": Decimal("0.01114")}
    )
    assert result.revenue == Decimal("0.0334")
    assert result.cogs_by_currency[0].amount == Decimal("0.0111")
    assert result.gross_profit == Decimal("0.0222")
    assert result.gross_profit_margin_percent == Decimal("66.5967")
