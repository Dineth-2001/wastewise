"""Shared quantity rules for procurement and advisory planning."""

from decimal import Decimal

COUNT_UNITS = frozenset({"each", "pack", "box"})
MAX_ORDER_QUANTITY = Decimal("99999999999.999")


def whole_unit(unit: str, *values: Decimal) -> bool:
    return unit not in COUNT_UNITS or all(value == value.to_integral_value() for value in values)


def meets_order_terms(quantity: Decimal, minimum: Decimal, multiple: Decimal, unit: str) -> bool:
    return (
        whole_unit(unit, quantity, minimum, multiple)
        and quantity >= minimum
        and quantity % multiple == 0
    )
