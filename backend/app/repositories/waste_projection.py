from datetime import date
from decimal import Decimal
from uuid import UUID

from sqlalchemy import Subquery, case, func, select
from sqlalchemy.engine import RowMapping
from sqlalchemy.orm import Session

from app.models import InventoryBatch, InventoryReceipt, Sale, SaleItem
from app.repositories.analytics import EventScope
from app.repositories.inventory import RECEIPT_BATCH
from app.repositories.inventory_reports import acquisition_value
from app.repositories.sales import ITEM_SALE

MAX_POSITIVE_BATCHES = 5_000


def current_sales(db: Session, events: EventScope, listing_id: UUID) -> Decimal | None:
    if events.store_id is None:
        raise ValueError("Current-day sales require a store scope")
    # At most one item per sale and listing. Use an indexed item lookup for each
    # bounded sale header instead of joining two potentially large relations.
    item_quantity = (
        select(SaleItem.quantity)
        .where(ITEM_SALE, SaleItem.store_product_id == listing_id)
        .correlate(Sale)
        .scalar_subquery()
    )
    return db.scalar(
        select(func.sum(item_quantity))
        .select_from(Sale)
        .where(
            Sale.organization_id == events.org_id,
            Sale.store_id == events.store_id,
            events.dates(Sale.sold_at),
        )
    )


def positive_batches(org_id: UUID, store_id: UUID, listing_id: UUID, today: date) -> Subquery:
    batch = InventoryBatch
    return (
        select(
            batch.id.label("batch_id"),
            batch.current_quantity.label("starting_quantity"),
            batch.expiry_date,
            batch.received_at,
            batch.status,
            batch.unit_cost,
            batch.acquisition_cost_origin.label("origin"),
            InventoryReceipt.currency_code.label("currency"),
            acquisition_value().label("exposure"),
            case(
                (batch.status.not_in(("available", "quarantined")), "invalid"),
                (batch.expiry_date < today, "already_expired"),
                (batch.status == "quarantined", "quarantined"),
                else_="sellable",
            ).label("classification"),
        )
        .select_from(batch)
        .outerjoin(InventoryReceipt, RECEIPT_BATCH)
        .where(
            batch.organization_id == org_id,
            batch.store_id == store_id,
            batch.store_product_id == listing_id,
            batch.current_quantity > 0,
        )
        .subquery()
    )


def inventory_groups(db: Session, batches: Subquery) -> list[RowMapping]:
    columns = batches.c
    return list(
        db.execute(
            select(
                columns.classification,
                columns.currency,
                columns.origin,
                func.count().label("batch_count"),
                func.sum(columns.starting_quantity).label("quantity"),
                func.sum(columns.exposure).label("exposure"),
                func.sum(func.sum(columns.starting_quantity)).over().label("physical_quantity"),
            ).group_by(columns.classification, columns.currency, columns.origin)
        ).mappings()
    )


def inventory_details(db: Session, batches: Subquery) -> list[RowMapping]:
    columns = batches.c
    return list(
        db.execute(
            select(
                columns.batch_id,
                columns.starting_quantity,
                columns.expiry_date,
                columns.received_at,
                columns.status,
                columns.unit_cost,
                columns.origin,
                columns.currency,
                columns.classification,
            )
            .order_by(columns.expiry_date.asc().nulls_last(), columns.received_at, columns.batch_id)
            .limit(MAX_POSITIVE_BATCHES + 1)
        ).mappings()
    )
