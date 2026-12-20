from datetime import datetime
from decimal import Decimal
from typing import Literal, Self
from uuid import UUID

from pydantic import BaseModel, Field, field_serializer, model_validator

from app.schemas.catalogue import RequestModel
from app.schemas.inventory import CostOrigin, Notes, Timestamp
from app.schemas.procurement import PositiveQuantity

WasteReason = Literal["expired", "spoiled", "damaged", "quality_issue", "other"]


class WasteCreate(RequestModel):
    batch_id: UUID
    quantity: PositiveQuantity
    reason: WasteReason
    notes: Notes | None = None

    @model_validator(mode="after")
    def require_explanation(self) -> Self:
        if self.reason in {"quality_issue", "other"} and self.notes is None:
            raise ValueError("This waste reason requires explanatory notes")
        return self


class WasteDetailQuery(RequestModel):
    include_inactive_store: bool = False


class WasteQuery(RequestModel):
    limit: int = Field(default=20, ge=1, le=100)
    offset: int = Field(default=0, ge=0, le=9223372036854775807)
    include_inactive_store: bool = False
    sort: Literal["wasted_at"] = "wasted_at"
    order: Literal["desc", "asc"] = "desc"
    product_id: UUID | None = None
    store_product_id: UUID | None = None
    batch_id: UUID | None = None
    reason: WasteReason | None = None
    recorded_by: UUID | None = None
    acquisition_currency_code: str | None = Field(default=None, pattern=r"^[A-Z]{3}$")
    wasted_from: Timestamp | None = None
    wasted_to: Timestamp | None = None

    @model_validator(mode="after")
    def valid_range(self) -> Self:
        if self.wasted_from is not None and self.wasted_to is not None:
            if self.wasted_from >= self.wasted_to:
                raise ValueError("Timestamp range must be increasing")
        return self


class WasteResponse(BaseModel):
    id: UUID
    organization_id: UUID
    store_id: UUID
    store_product_id: UUID
    batch_id: UUID
    recorded_by: UUID
    quantity: Decimal
    reason: WasteReason
    notes: str | None
    unit_acquisition_cost: Decimal
    acquisition_currency_code: str
    acquisition_cost_origin: CostOrigin
    waste_cost: Decimal
    wasted_at: datetime
    created_at: datetime
    movement_id: UUID

    @field_serializer("quantity")
    def quantity_text(self, value: Decimal) -> str:
        return format(value, ".3f")

    @field_serializer("unit_acquisition_cost", "waste_cost")
    def money_text(self, value: Decimal) -> str:
        return format(value, ".4f")
