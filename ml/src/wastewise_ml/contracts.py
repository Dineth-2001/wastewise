"""Version 1 daily sales observation contract."""

import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation, localcontext
from typing import Literal, cast
from unicodedata import category

SCHEMA_ID = "daily_sales"
SCHEMA_VERSION = 1
IDENTIFIER_BYTES = 256
UNITS = frozenset({"each", "pack", "box", "g", "kg", "ml", "l"})
COUNT_UNITS = frozenset({"each", "pack", "box"})
DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
QUANTITY = re.compile(r"[0-9]+(?:\.[0-9]+)?", re.ASCII)
MAX_QUANTITY = Decimal("99999999999999999.999")
SCALE = Decimal("0.001")
SourceType = Literal["operational", "external", "synthetic"]
ObservationType = Literal[
    "transaction_derived_daily_sales", "observed_daily_sales", "simulated_daily_sales"
]
SOURCE_OBSERVATIONS = {
    "operational": "transaction_derived_daily_sales",
    "external": "observed_daily_sales",
    "synthetic": "simulated_daily_sales",
}
COLUMNS = (
    "source_store_id",
    "source_product_id",
    "observation_date",
    "sales_quantity",
    "quantity_unit",
    "observation_status",
)


class RowError(ValueError):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def iso_date(value: object) -> date:
    if type(value) is not str or not DATE.fullmatch(value):
        raise ValueError("Expected an ISO calendar date")
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise ValueError("Invalid ISO calendar date") from None


def identifier(value: object) -> str:
    if type(value) is str and value.strip() and not any(category(char) == "Cc" for char in value):
        try:
            if len(value.encode("utf-8")) <= IDENTIFIER_BYTES:
                return value
        except UnicodeError:
            pass
    raise RowError("invalid_identifier")


def quantity(value: object, unit: str) -> Decimal:
    if type(value) is str and len(value) <= 21 and QUANTITY.fullmatch(value):
        try:
            value = Decimal(value)
        except InvalidOperation:
            raise RowError("invalid_quantity") from None
    if (
        type(value) is not Decimal
        or not value.is_finite()
        or not 0 <= value <= MAX_QUANTITY
        or cast(int, value.as_tuple().exponent) < -3
        or (unit in COUNT_UNITS and value != value.to_integral_value())
    ):
        raise RowError("invalid_quantity")
    with localcontext() as context:
        context.prec = 20
        return abs(value).quantize(SCALE)


@dataclass(frozen=True)
class DailySale:
    source_store_id: str
    source_product_id: str
    observation_date: date
    sales_quantity: Decimal | None
    quantity_unit: str
    observation_status: Literal["recorded", "unavailable"]

    @property
    def key(self) -> tuple[str, str, date]:
        return (self.source_store_id, self.source_product_id, self.observation_date)

    def canonical_values(self) -> list[str | None]:
        return [
            self.source_store_id,
            self.source_product_id,
            self.observation_date.isoformat(),
            None if self.sales_quantity is None else format(self.sales_quantity, ".3f"),
            self.quantity_unit,
            self.observation_status,
        ]


def daily_sale(row: Mapping[str, object], *, from_arrow: bool = False) -> DailySale:
    if not isinstance(row, Mapping) or row.keys() != set(COLUMNS):
        raise RowError("invalid_columns")
    store = identifier(row["source_store_id"])
    product = identifier(row["source_product_id"])
    day = row["observation_date"]
    if not from_arrow:
        try:
            day = iso_date(day)
        except ValueError:
            raise RowError("invalid_date") from None
    if type(day) is not date:
        raise RowError("invalid_date")
    unit = row["quantity_unit"]
    if type(unit) is not str or unit not in UNITS:
        raise RowError("invalid_unit")
    status = row["observation_status"]
    raw = row["sales_quantity"]
    if type(status) is not str:
        raise RowError("invalid_status_quantity")
    if status == "recorded" and raw is not None:
        amount = quantity(raw, unit)
    elif status == "unavailable" and raw is None:
        amount = None
    else:
        raise RowError("invalid_status_quantity")
    return DailySale(
        store, product, day, amount, unit, cast(Literal["recorded", "unavailable"], status)
    )
