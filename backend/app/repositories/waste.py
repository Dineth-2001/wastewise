from collections.abc import Sequence
from typing import cast
from uuid import UUID

from sqlalchemy import ColumnElement, and_, select, true
from sqlalchemy.orm import Session

from app.models import InventoryMovement, StoreProduct, WasteRecord
from app.repositories.pages import page_relation, page_sort
from app.schemas.catalogue import PageQuery
from app.schemas.waste import WasteQuery

MOVEMENT_LINK = and_(
    InventoryMovement.waste_record_id == WasteRecord.id,
    InventoryMovement.organization_id == WasteRecord.organization_id,
    InventoryMovement.store_id == WasteRecord.store_id,
    InventoryMovement.batch_id == WasteRecord.batch_id,
)


def existing(
    db: Session, org_id: UUID, store_id: UUID, actor: UUID, key: str
) -> WasteRecord | None:
    return db.scalar(
        select(WasteRecord).where(
            WasteRecord.organization_id == org_id,
            WasteRecord.store_id == store_id,
            WasteRecord.recorded_by == actor,
            WasteRecord.idempotency_key == key,
        )
    )


def detail(
    db: Session,
    org_id: UUID,
    store_id: UUID,
    waste_id: UUID,
    visible: ColumnElement[bool],
) -> tuple[WasteRecord, UUID | None] | None:
    return (
        db.execute(
            select(WasteRecord, InventoryMovement.id)
            .select_from(WasteRecord)
            .outerjoin(InventoryMovement, MOVEMENT_LINK)
            .where(
                WasteRecord.organization_id == org_id,
                WasteRecord.store_id == store_id,
                WasteRecord.id == waste_id,
                visible,
            )
        )
        .tuples()
        .one_or_none()
    )


def waste_page(
    db: Session, org_id: UUID, store_id: UUID, visible: ColumnElement[bool], query: WasteQuery
) -> tuple[Sequence[tuple[WasteRecord, UUID | None]], int]:
    matching = select(WasteRecord.id, WasteRecord.wasted_at.label("sort_key")).where(
        WasteRecord.organization_id == org_id,
        WasteRecord.store_id == store_id,
        visible,
    )
    for column, value in (
        (WasteRecord.store_product_id, query.store_product_id),
        (WasteRecord.batch_id, query.batch_id),
        (WasteRecord.reason, query.reason),
        (WasteRecord.recorded_by, query.recorded_by),
        (WasteRecord.acquisition_currency_code, query.acquisition_currency_code),
    ):
        if value is not None:
            matching = matching.where(column == value)
    if query.wasted_from is not None:
        matching = matching.where(WasteRecord.wasted_at >= query.wasted_from)
    if query.wasted_to is not None:
        matching = matching.where(WasteRecord.wasted_at < query.wasted_to)
    if query.product_id is not None:
        matching = matching.join(
            StoreProduct,
            and_(
                StoreProduct.organization_id == WasteRecord.organization_id,
                StoreProduct.store_id == WasteRecord.store_id,
                StoreProduct.id == WasteRecord.store_product_id,
            ),
        ).where(StoreProduct.product_id == query.product_id)
    paging = PageQuery(limit=query.limit, offset=query.offset, order=query.order)
    page, total = page_relation(matching, paging)
    rows = db.execute(
        select(WasteRecord, InventoryMovement.id, total.c.total)
        .select_from(
            total.outerjoin(page, true())
            .outerjoin(WasteRecord, WasteRecord.id == page.c.id)
            .outerjoin(InventoryMovement, MOVEMENT_LINK)
        )
        .order_by(page_sort(page, paging), page.c.id)
    ).all()
    return [(record, movement_id) for record, movement_id, _ in rows if record is not None], cast(
        int, rows[0][-1]
    )
