from datetime import UTC, datetime
from decimal import Decimal
from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.models import SupplierProduct
from app.schemas.procurement import ItemCreate, OrderCreate, SupplierPatch, TermsCreate
from app.services.catalogue_access import CatalogueError, Conflict
from app.services.procurement import check_delivery, validate_quantity, verify_quote


@pytest.mark.parametrize("invalid", [0.5, "0", "-1", "1e1", "NaN", "0.0001", "100000000000"])
def test_order_quantity_wire_format(invalid: object) -> None:
    with pytest.raises(ValidationError):
        ItemCreate.model_validate({"store_product_id": str(uuid4()), "ordered_quantity": invalid})


@pytest.mark.parametrize("value", ["2035-1-01", "2035-02-30", "2035-01-01T00:00:00", 2112])
def test_date_requires_iso_calendar_day(value: object) -> None:
    with pytest.raises(ValidationError):
        OrderCreate.model_validate({"supplier_id": str(uuid4()), "expected_delivery_date": value})


def test_fractional_terms_are_measured_from_zero() -> None:
    terms = SupplierProduct(
        minimum_order_quantity=Decimal("1.100"), order_multiple=Decimal("0.250")
    )
    validate_quantity(Decimal("1.250"), terms, "kg")
    for quantity, unit in (("1.100", "kg"), ("1.350", "kg"), ("1.250", "each")):
        with pytest.raises(Conflict, match="ordering terms"):
            validate_quantity(Decimal(quantity), terms, unit)


def test_contact_and_terms_validation() -> None:
    assert SupplierPatch(email=None).model_dump(exclude_unset=True) == {"email": None}
    with pytest.raises(ValidationError):
        SupplierPatch.model_validate({"name": None})
    minimum_terms = {
        "product_id": str(uuid4()),
        "unit_cost": "0.0000",
        "lead_time_days": 0,
        "minimum_order_quantity": "1",
        "order_multiple": "1",
    }
    assert TermsCreate.model_validate(minimum_terms).unit_cost == Decimal("0.0000")
    for change in ({"lead_time_days": -1}, {"lead_time_days": True}, {"order_multiple": "0"}):
        with pytest.raises(ValidationError):
            TermsCreate.model_validate(minimum_terms | change)


def test_local_date_and_quote_guard() -> None:
    target = datetime(2035, 1, 1, tzinfo=UTC).date()
    check_delivery(target, "Asia/Colombo", datetime(2035, 1, 1, 18, 29, tzinfo=UTC))
    with pytest.raises(CatalogueError, match="current date"):
        check_delivery(target, "Asia/Colombo", datetime(2035, 1, 1, 18, 30, tzinfo=UTC))
    verify_quote(Decimal("1.5"), Decimal("1.5000"))
    with pytest.raises(Conflict, match="price changed"):
        verify_quote(Decimal("1.5"), Decimal("1.5001"))
