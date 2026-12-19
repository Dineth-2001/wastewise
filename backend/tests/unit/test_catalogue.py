from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.schemas.catalogue import (
    ListingCreate,
    ListingPatch,
    ProductCreate,
    ProductPatch,
    StoreCreate,
    StoresQuery,
)


def test_store_validation() -> None:
    values = {"name": " Colombo ", "code": " lk-1 ", "timezone": "Asia/Colombo"}
    store = StoreCreate.model_validate(values)
    assert (store.name, store.code, store.timezone) == ("Colombo", "LK-1", "Asia/Colombo")
    for invalid in (
        {"timezone": "Bad/Zone"},
        {"timezone": "localtime"},
        {"name": "  "},
        {"code": 12},
        {"code": "A" * 31},
        {"address": "bad\x00address"},
    ):
        with pytest.raises(ValidationError):
            StoreCreate.model_validate(values | invalid)


def test_product_validation_and_patch_fields() -> None:
    values = {
        "category_id": "fe41676b-f6ca-4879-9a46-d034e37b0311",
        "sku": " ab-01 ",
        "name": "Yogurt",
        "unit_of_measure": "each",
        "is_perishable": True,
        "barcode": "00420",
        "default_shelf_life_days": 1,
    }
    result = ProductCreate.model_validate(values)
    assert result.sku == "AB-01"
    assert result.barcode == "00420"
    for invalid in (
        {"unit_of_measure": "pallet"},
        {"default_shelf_life_days": 0},
        {"default_shelf_life_days": 2147483648},
        {"default_shelf_life_days": True},
        {"is_perishable": "true"},
    ):
        with pytest.raises(ValidationError):
            ProductCreate.model_validate(values | invalid)
    assert ProductPatch(description=None).model_dump(exclude_unset=True) == {"description": None}
    for invalid_patch in (
        {},
        {"name": None},
        {"category_id": None},
        {"sku": "changed"},
        {"is_active": False},
        {"unit_of_measure": "kg"},
        {"org_id": "wrong"},
    ):
        with pytest.raises(ValidationError):
            ProductPatch.model_validate(invalid_patch)


@pytest.mark.parametrize(
    "value",
    [0.1, 0, True, "NaN", "Infinity", "-0.1", ".25", "1e2", "0.00001", "10000000000", " 1", "١٢"],
)
def test_amount_rejects_unsupported_input(value: object) -> None:
    with pytest.raises(ValidationError):
        ListingPatch.model_validate({"selling_price": value})


def test_decimal_boundary_and_null() -> None:
    listing = ListingCreate.model_validate(
        {
            "product_id": "fe41676b-f6ca-4879-9a46-d034e37b0311",
            "selling_price": "9999999999.9999",
            "reorder_point": "99999999999.999",
            "safety_stock": "0",
        }
    )
    assert listing.selling_price == Decimal("9999999999.9999")
    assert listing.reorder_point == Decimal("99999999999.999")
    assert ListingPatch(max_stock=None).model_dump(exclude_unset=True) == {"max_stock": None}
    with pytest.raises(ValidationError):
        ListingPatch.model_validate({"safety_stock": "1.0001"})


def test_page_and_search_validation() -> None:
    assert StoresQuery(q="x" * 200).q == "x" * 200
    assert StoresQuery(q=" abc ").q == "abc"
    for invalid in (
        {"q": "x" * 201},
        {"q": "  "},
        {"q": "\x00"},
        {"limit": 0},
        {"limit": 101},
        {"offset": -1},
        {"offset": 9223372036854775808},
        {"sort": "unknown"},
        {"org_id": "ignored"},
    ):
        with pytest.raises(ValidationError):
            StoresQuery.model_validate(invalid)
