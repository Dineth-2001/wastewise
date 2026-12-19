from collections.abc import Sequence
from datetime import date
from decimal import Decimal
from typing import cast
from uuid import UUID

from sqlalchemy import ColumnElement, and_, func, select, true
from sqlalchemy.orm import Session

from app.models import (
    InventoryBatch,
    InventoryReceipt,
    Sale,
    SaleAllocation,
    SaleItem,
    StoreProduct,
)
from app.repositories.inventory import RECEIPT_BATCH
from app.repositories.inventory_reports import fefo
from app.repositories.pages import page_relation, page_sort, search
from app.schemas.sales import SaleQuery

ITEM_SALE = and_(
    SaleItem.organization_id == Sale.organization_id,
    SaleItem.store_id == Sale.store_id,
    SaleItem.sale_id == Sale.id,
)
ALLOCATION_ITEM = and_(
    SaleAllocation.organization_id == SaleItem.organization_id,
    SaleAllocation.store_id == SaleItem.store_id,
    SaleAllocation.store_product_id == SaleItem.store_product_id,
    SaleAllocation.sale_item_id == SaleItem.id,
)


def candidates(
    db: Session, org_id: UUID, store_id: UUID, listing_id: UUID, today: date, limit: int
) -> Sequence[tuple[UUID, Decimal]]:
    query = (
        fefo(org_id, store_id, listing_id, today)
        .with_only_columns(InventoryBatch.id, InventoryBatch.current_quantity)
        .limit(limit)
    )
    return db.execute(query).tuples().all()


def sellable_quantity(
    db: Session, org_id: UUID, store_id: UUID, listing_id: UUID, today: date
) -> Decimal:
    query = (
        fefo(org_id, store_id, listing_id, today)
        .order_by(None)
        .with_only_columns(func.coalesce(func.sum(InventoryBatch.current_quantity), 0))
    )
    return cast(Decimal, db.scalar(query))


def acquisition_currencies(
    db: Session, org_id: UUID, store_id: UUID, batch_ids: set[UUID]
) -> dict[UUID, str]:
    query = (
        select(InventoryBatch.id, InventoryReceipt.currency_code)
        .join(InventoryReceipt, RECEIPT_BATCH)
        .where(
            InventoryBatch.organization_id == org_id,
            InventoryBatch.store_id == store_id,
            InventoryBatch.id.in_(batch_ids),
        )
    )
    return dict(db.execute(query).tuples().all())


def replay_id(db: Session, org_id: UUID, store_id: UUID, actor: UUID, key: str) -> Sale | None:
    return db.scalar(
        select(Sale).where(
            Sale.organization_id == org_id,
            Sale.store_id == store_id,
            Sale.recorded_by == actor,
            Sale.idempotency_key == key,
        )
    )


def detail(
    db: Session, org_id: UUID, store_id: UUID, sale_id: UUID, visible: ColumnElement[bool]
) -> Sequence[tuple[Sale, SaleItem, SaleAllocation]]:
    return (
        db.execute(
            select(Sale, SaleItem, SaleAllocation)
            .join(SaleItem, ITEM_SALE)
            .join(SaleAllocation, ALLOCATION_ITEM)
            .where(
                Sale.organization_id == org_id,
                Sale.store_id == store_id,
                Sale.id == sale_id,
                visible,
            )
            .order_by(SaleItem.store_product_id, SaleAllocation.allocation_sequence)
        )
        .tuples()
        .all()
    )


def sale_page(
    db: Session, org_id: UUID, store_id: UUID, visible: ColumnElement[bool], query: SaleQuery
) -> tuple[Sequence[tuple[Sale, int, Decimal, Decimal, str, Decimal]], int]:
    matching = select(Sale.id, Sale.sold_at.label("sort_key")).where(
        Sale.organization_id == org_id,
        Sale.store_id == store_id,
        visible,
    )
    if query.transaction_number is not None:
        matching = matching.where(Sale.transaction_number == query.transaction_number.upper())
    if query.recorded_by is not None:
        matching = matching.where(Sale.recorded_by == query.recorded_by)
    if query.sold_from is not None:
        matching = matching.where(Sale.sold_at >= query.sold_from)
    if query.sold_to is not None:
        matching = matching.where(Sale.sold_at < query.sold_to)
    if query.q is not None:
        matching = matching.where(search(query.q, Sale.transaction_number, Sale.external_reference))
    if query.product_id is not None or query.store_product_id is not None:
        items = select(SaleItem.id).where(ITEM_SALE)
        if query.store_product_id is not None:
            items = items.where(SaleItem.store_product_id == query.store_product_id)
        if query.product_id is not None:
            items = items.join(
                StoreProduct,
                and_(
                    StoreProduct.organization_id == SaleItem.organization_id,
                    StoreProduct.store_id == SaleItem.store_id,
                    StoreProduct.id == SaleItem.store_product_id,
                ),
            ).where(StoreProduct.product_id == query.product_id)
        matching = matching.where(items.exists())
    page, total = page_relation(matching, query)
    amounts = (
        select(
            SaleItem.sale_id,
            func.count(SaleItem.id).label("item_count"),
            func.sum(SaleItem.quantity * SaleItem.unit_list_price).label("list_value"),
            func.sum(SaleItem.quantity * SaleItem.unit_selling_price).label("revenue"),
        )
        .join(page, page.c.id == SaleItem.sale_id)
        .group_by(SaleItem.sale_id)
        .subquery()
    )
    costs = (
        select(
            SaleItem.sale_id,
            SaleAllocation.acquisition_currency_code.label("currency"),
            func.sum(SaleAllocation.quantity * SaleAllocation.unit_acquisition_cost).label("cost"),
        )
        .select_from(SaleAllocation)
        .join(SaleItem, ALLOCATION_ITEM)
        .join(page, page.c.id == SaleItem.sale_id)
        .group_by(SaleItem.sale_id, SaleAllocation.acquisition_currency_code)
        .subquery()
    )
    rows = db.execute(
        select(
            Sale,
            amounts.c.item_count,
            amounts.c.list_value,
            amounts.c.revenue,
            costs.c.currency,
            costs.c.cost,
            total.c.total,
        )
        .select_from(
            total.outerjoin(page, true())
            .outerjoin(Sale, Sale.id == page.c.id)
            .outerjoin(amounts, amounts.c.sale_id == Sale.id)
            .outerjoin(costs, costs.c.sale_id == Sale.id)
        )
        .order_by(page_sort(page, query), page.c.id, costs.c.currency)
    ).all()
    return [
        (sale, count, list_value, revenue, currency, cost)
        for sale, count, list_value, revenue, currency, cost, _ in rows
        if sale is not None
    ], cast(int, rows[0][-1])
