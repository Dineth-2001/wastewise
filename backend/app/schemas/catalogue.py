import re
from datetime import datetime
from decimal import Decimal
from functools import lru_cache
from typing import Annotated, ClassVar, Literal, Self, TypeVar
from uuid import UUID
from zoneinfo import available_timezones

from pydantic import (
    AfterValidator,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    StrictBool,
    StrictInt,
    StringConstraints,
    field_serializer,
    model_validator,
)
from pydantic.json_schema import SkipJsonSchema


def clean_text(value: str) -> str:
    if "\x00" in value:
        raise ValueError("NUL characters are unsupported")
    return value


def canonical(value: str) -> str:
    return clean_text(value).strip().upper()


def trimmed(value: str) -> str:
    return clean_text(value).strip()


def price(value: object) -> Decimal:
    return parse_decimal(value, 10, 4)


def quantity(value: object) -> Decimal:
    return parse_decimal(value, 11, 3)


def parse_decimal(value: object, integer_digits: int, scale: int) -> Decimal:
    pattern = rf"[0-9]{{1,{integer_digits}}}(?:\.[0-9]{{1,{scale}}})?"
    if not isinstance(value, str) or not re.fullmatch(pattern, value):
        raise ValueError("Expected a nonnegative decimal string within the allowed precision")
    return Decimal(value)


@lru_cache(maxsize=1)
def iana_timezones() -> set[str]:
    zones = available_timezones()
    if not {"UTC", "Asia/Colombo"} <= zones:
        raise RuntimeError("IANA timezone data is unavailable")
    return zones


def timezone_key(value: str) -> str:
    if value not in iana_timezones():
        raise ValueError("Expected an IANA timezone")
    return value


BusinessType = Literal["supermarket", "grocery_store", "bakery", "restaurant", "other"]
Unit = Literal["each", "kg", "g", "l", "ml", "pack", "box"]
Name = Annotated[str, AfterValidator(trimmed), Field(min_length=1, max_length=200)]
CategoryName = Annotated[str, AfterValidator(trimmed), Field(min_length=1, max_length=150)]
StoreCode = Annotated[str, AfterValidator(canonical), Field(min_length=1, max_length=30)]
Sku = Annotated[str, AfterValidator(canonical), Field(min_length=1, max_length=50)]
Barcode = Annotated[str, StringConstraints(max_length=64), AfterValidator(clean_text)]
TextValue = Annotated[str, AfterValidator(clean_text)]
Timezone = Annotated[str, StringConstraints(max_length=100), AfterValidator(timezone_key)]
ShelfLife = Annotated[StrictInt, Field(ge=1, le=2147483647)]
Price = Annotated[Decimal, BeforeValidator(price, json_schema_input_type=str)]
Quantity = Annotated[Decimal, BeforeValidator(quantity, json_schema_input_type=str)]


class RequestModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Patch(RequestModel):
    nullable_fields: ClassVar[frozenset[str]] = frozenset()

    @model_validator(mode="after")
    def validate_patch(self) -> Self:
        if not self.model_fields_set:
            raise ValueError("Supply at least one update field")
        for field in self.model_fields_set - self.nullable_fields:
            if getattr(self, field) is None:
                raise ValueError("Only nullable fields may be cleared")
        return self


class OrganizationPatch(Patch):
    name: Name | SkipJsonSchema[None] = None
    business_type: BusinessType | SkipJsonSchema[None] = None


class StoreCreate(RequestModel):
    name: Name
    code: StoreCode
    timezone: Timezone
    address: TextValue | None = None


class StorePatch(Patch):
    nullable_fields = frozenset({"address"})
    name: Name | SkipJsonSchema[None] = None
    address: TextValue | None = None


class CategoryCreate(RequestModel):
    name: CategoryName
    description: TextValue | None = None


class CategoryPatch(Patch):
    nullable_fields = frozenset({"description"})
    name: CategoryName | SkipJsonSchema[None] = None
    description: TextValue | None = None


class ProductCreate(RequestModel):
    category_id: UUID
    sku: Sku
    name: Name
    unit_of_measure: Unit
    is_perishable: StrictBool
    barcode: Barcode | None = None
    description: TextValue | None = None
    default_shelf_life_days: ShelfLife | None = None


class ProductPatch(Patch):
    nullable_fields = frozenset({"barcode", "description", "default_shelf_life_days"})
    category_id: UUID | SkipJsonSchema[None] = None
    name: Name | SkipJsonSchema[None] = None
    barcode: Barcode | None = None
    description: TextValue | None = None
    default_shelf_life_days: ShelfLife | None = None


class ListingCreate(RequestModel):
    product_id: UUID
    selling_price: Price
    reorder_point: Quantity
    safety_stock: Quantity
    max_stock: Quantity | None = None


class ListingPatch(Patch):
    nullable_fields = frozenset({"max_stock"})
    selling_price: Price | SkipJsonSchema[None] = None
    reorder_point: Quantity | SkipJsonSchema[None] = None
    safety_stock: Quantity | SkipJsonSchema[None] = None
    max_stock: Quantity | None = None


class Resource(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    is_active: bool
    created_at: datetime
    updated_at: datetime


class OrganizationResponse(Resource):
    name: str
    business_type: BusinessType
    currency_code: str


class StoreResponse(Resource):
    organization_id: UUID
    name: str
    code: str
    address: str | None
    timezone: str


class CategoryResponse(Resource):
    organization_id: UUID
    name: str
    description: str | None


class ProductResponse(Resource):
    organization_id: UUID
    category_id: UUID
    sku: str
    name: str
    unit_of_measure: Unit
    is_perishable: bool
    barcode: str | None
    description: str | None
    default_shelf_life_days: int | None


class ListingResponse(Resource):
    organization_id: UUID
    store_id: UUID
    product_id: UUID
    selling_price: Decimal
    reorder_point: Decimal
    safety_stock: Decimal
    max_stock: Decimal | None

    @field_serializer("selling_price", when_used="json")
    def serialize_price(self, value: Decimal) -> str:
        return format(value, ".4f")

    @field_serializer("reorder_point", "safety_stock", "max_stock", when_used="json")
    def serialize_quantity(self, value: Decimal | None) -> str | None:
        return format(value, ".3f") if value is not None else None


Item = TypeVar("Item", bound=Resource)


class Page[Item: Resource](BaseModel):
    items: list[Item]
    total: int
    limit: int
    offset: int


class PageQuery(RequestModel):
    limit: int = Field(default=20, ge=1, le=100)
    offset: int = Field(default=0, ge=0, le=9223372036854775807)
    q: (
        Annotated[str, StringConstraints(min_length=1, max_length=200), AfterValidator(trimmed)]
        | None
    ) = None
    order: Literal["asc", "desc"] = "asc"

    @model_validator(mode="after")
    def validate_search(self) -> Self:
        if self.q == "":
            raise ValueError("Search must contain a nonblank character")
        return self


class StatusQuery(PageQuery):
    status: Literal["active", "inactive", "all"] = "active"


class OrganizationsQuery(PageQuery):
    sort: Literal["name", "created_at"] = "name"
    business_type: BusinessType | None = None


class StoresQuery(StatusQuery):
    sort: Literal["name", "code", "created_at"] = "name"


class CategoriesQuery(StatusQuery):
    sort: Literal["name", "created_at"] = "name"


class ProductsQuery(StatusQuery):
    sort: Literal["name", "sku", "created_at"] = "name"
    category_id: UUID | None = None
    unit_of_measure: Unit | None = None
    is_perishable: bool | None = None


class ListingsQuery(StatusQuery):
    sort: Literal["sku", "selling_price", "created_at"] = "sku"
    product_id: UUID | None = None


class DetailQuery(RequestModel):
    include_inactive: bool = False
