from datetime import date, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import ColumnElement, Select, and_, func, join, or_, select, true
from sqlalchemy.engine import RowMapping
from sqlalchemy.orm import Session

from app.models import (
    Category,
    InventoryBatch,
    InventoryMovement,
    InventoryReceipt,
    Organization,
    Product,
    Store,
    StoreProduct,
)
from app.repositories.inventory import BATCH_LISTING, MOVEMENT_BATCH, RECEIPT_BATCH
from app.repositories.pages import page_relation, page_sort, search
from app.schemas.inventory import (
    ExpiringBatch,
    ExpiringQuery,
    InventoryValuation,
    ReconciliationBatch,
    ReconciliationQuery,
    ReconciliationResponse,
    SummaryListing,
    SummaryQuery,
)

CATALOGUE = (
    join(
        StoreProduct,
        Store,
        and_(
            StoreProduct.organization_id == Store.organization_id, StoreProduct.store_id == Store.id
        ),
    )
    .join(Organization, Organization.id == Store.organization_id)
    .join(
        Product,
        and_(
            StoreProduct.organization_id == Product.organization_id,
            StoreProduct.product_id == Product.id,
        ),
    )
    .join(
        Category,
        and_(
            Category.organization_id == Product.organization_id, Product.category_id == Category.id
        ),
    )
)
OPERATIONAL = and_(
    Organization.is_active,
    Store.is_active,
    StoreProduct.is_active,
    Product.is_active,
    Category.is_active,
)


def sellable(today: date) -> ColumnElement[bool]:
    return and_(
        OPERATIONAL,
        InventoryBatch.status == "available",
        InventoryBatch.current_quantity > 0,
        or_(InventoryBatch.expiry_date.is_(None), InventoryBatch.expiry_date >= today),
    )


def near_sellable_expiry(today: date, window_days: int) -> ColumnElement[bool]:
    return sellable(today) & InventoryBatch.expiry_date.between(
        today, today + timedelta(days=window_days)
    )


def acquisition_value() -> ColumnElement[Decimal]:
    return InventoryBatch.current_quantity * InventoryBatch.unit_cost


def fefo(
    org_id: UUID, store_id: UUID, listing_id: UUID, today: date
) -> Select[tuple[InventoryBatch]]:
    return (
        select(InventoryBatch)
        .select_from(CATALOGUE.join(InventoryBatch, BATCH_LISTING))
        .where(
            StoreProduct.organization_id == org_id,
            StoreProduct.store_id == store_id,
            StoreProduct.id == listing_id,
            sellable(today),
        )
        .order_by(
            InventoryBatch.expiry_date.asc().nulls_last(),
            InventoryBatch.received_at,
            InventoryBatch.id,
        )
    )


def summary(
    db: Session,
    org_id: UUID,
    store_id: UUID,
    visible: ColumnElement[bool],
    today: date,
    query: SummaryQuery,
) -> tuple[list[SummaryListing], int]:
    batch = InventoryBatch
    positive = batch.current_quantity > 0
    is_sellable = sellable(today)
    is_expired = batch.expiry_date < today
    near_expiry = near_sellable_expiry(today, query.window_days)
    matches = (
        select(
            StoreProduct.id,
            Product.id.label("product_id"),
            Product.name.label("product_name"),
            Product.sku,
            Product.unit_of_measure,
            OPERATIONAL.label("operationally_eligible"),
            func.coalesce(func.sum(batch.current_quantity).filter(positive), 0).label(
                "physical_quantity"
            ),
            func.coalesce(func.sum(batch.current_quantity).filter(is_sellable), 0).label(
                "sellable_quantity"
            ),
            func.coalesce(func.sum(batch.current_quantity).filter(positive & is_expired), 0).label(
                "expired_quantity"
            ),
            func.coalesce(
                func.sum(batch.current_quantity).filter(positive & (batch.status == "quarantined")),
                0,
            ).label("quarantined_quantity"),
            func.coalesce(func.sum(batch.current_quantity).filter(near_expiry), 0).label(
                "near_expiry_quantity"
            ),
            func.count(batch.id)
            .filter(positive & batch.status.in_(("available", "quarantined")))
            .label("active_batch_count"),
            func.min(batch.expiry_date).filter(is_sellable).label("earliest_sellable_expiry_date"),
        )
        .select_from(CATALOGUE.outerjoin(batch, BATCH_LISTING & positive))
        .where(StoreProduct.organization_id == org_id, StoreProduct.store_id == store_id, visible)
        .group_by(StoreProduct.id, Product.id, OPERATIONAL)
        .having(OPERATIONAL | (func.count(batch.id) > 0))
    )
    if query.product_id is not None:
        matches = matches.where(Product.id == query.product_id)
    if query.store_product_id is not None:
        matches = matches.where(StoreProduct.id == query.store_product_id)
    if query.q is not None:
        matches = matches.where(search(query.q, Product.name, Product.sku))
    listings = matches.subquery()
    sort: ColumnElement[Any] = listings.c[query.sort]
    if query.sort == "product_name":
        sort = func.lower(sort)
    page, total = page_relation(select(listings, sort.label("sort_key")), query)

    # Value only the selected listings. Currency groups and the page share one statement.
    value = acquisition_value()
    amount = func.round(func.sum(value), 4)
    values = (
        select(
            batch.store_product_id,
            InventoryReceipt.currency_code,
            amount.label("inventory_value"),
            func.coalesce(func.round(func.sum(value).filter(is_sellable), 4), 0).label(
                "sellable_inventory_value"
            ),
            func.coalesce(func.round(func.sum(value).filter(is_expired), 4), 0).label(
                "expired_inventory_value"
            ),
        )
        .select_from(
            CATALOGUE.join(batch, BATCH_LISTING)
            .join(InventoryReceipt, RECEIPT_BATCH)
            .join(page, page.c.id == batch.store_product_id)
        )
        .where(StoreProduct.organization_id == org_id, StoreProduct.store_id == store_id, positive)
        .group_by(batch.store_product_id, InventoryReceipt.currency_code)
        .subquery()
    )
    rows = (
        db.execute(
            select(
                page,
                total.c.total,
                values.c.currency_code,
                values.c.inventory_value,
                values.c.sellable_inventory_value,
                values.c.expired_inventory_value,
            )
            .select_from(
                total.outerjoin(page, true()).outerjoin(
                    values, values.c.store_product_id == page.c.id
                )
            )
            .order_by(page_sort(page, query), page.c.id, values.c.currency_code)
        )
        .mappings()
        .all()
    )
    output: dict[UUID, SummaryListing] = {}
    for row in rows:
        if row["id"] is None:
            continue
        if row["id"] not in output:
            output[row["id"]] = SummaryListing.model_validate(
                dict(row, store_product_id=row["id"], valuations=[])
            )
        if row["currency_code"] is not None:
            output[row["id"]].valuations.append(InventoryValuation.model_validate(row))
    return list(output.values()), int(rows[0]["total"])


def expiry_order(columns: Any) -> tuple[Any, Any, Any]:
    return columns.expiry_date.asc().nulls_last(), columns.received_at.asc(), columns.id.asc()


def expiring(
    db: Session,
    org_id: UUID,
    store_id: UUID,
    visible: ColumnElement[bool],
    today: date,
    query: ExpiringQuery,
) -> tuple[list[ExpiringBatch], int]:
    batch = InventoryBatch
    matches = (
        select(
            batch.id,
            batch.store_product_id,
            batch.batch_number,
            batch.received_at,
            batch.expiry_date,
            batch.status,
            OPERATIONAL.label("operationally_eligible"),
            sellable(today).label("is_sellable"),
            batch.current_quantity.label("physical_quantity"),
            func.round(acquisition_value(), 4).label("acquisition_value"),
            InventoryReceipt.currency_code,
        )
        .select_from(CATALOGUE.join(batch, BATCH_LISTING).join(InventoryReceipt, RECEIPT_BATCH))
        .where(
            StoreProduct.organization_id == org_id,
            StoreProduct.store_id == store_id,
            batch.current_quantity > 0,
            visible,
        )
    )
    if query.view == "window":
        matches = matches.where(
            batch.expiry_date.between(today, today + timedelta(days=query.window_days))
        )
    elif query.view == "expired":
        matches = matches.where(batch.expiry_date < today)
    else:
        matches = matches.where(batch.expiry_date.is_(None))
    if query.product_id is not None:
        matches = matches.where(Product.id == query.product_id)
    if query.store_product_id is not None:
        matches = matches.where(StoreProduct.id == query.store_product_id)
    if query.status is not None:
        matches = matches.where(batch.status == query.status)
    matching = matches.cte()
    page = (
        select(matching)
        .order_by(*expiry_order(matching.c))
        .limit(query.limit)
        .offset(query.offset)
        .subquery()
    )
    total = select(func.count().label("total")).select_from(matching).subquery()
    rows = (
        db.execute(
            select(page, total.c.total)
            .select_from(total.outerjoin(page, true()))
            .order_by(*expiry_order(page.c))
        )
        .mappings()
        .all()
    )
    output = []
    for row in rows:
        if row["id"] is None:
            continue
        days = (row["expiry_date"] - today).days if row["expiry_date"] is not None else None
        if days is None:
            classification = "non_expiring"
        elif days < 0:
            classification = "expired"
        elif days == 0:
            classification = "expires_today"
        else:
            classification = "near_expiry"
        output.append(
            ExpiringBatch.model_validate(
                dict(row, days_until_expiry=days, expiry_classification=classification)
            )
        )
    return output, int(rows[0]["total"])


def reconciliation(
    db: Session,
    org_id: UUID,
    store_id: UUID,
    visible: ColumnElement[bool],
    query: ReconciliationQuery,
) -> ReconciliationResponse:
    batch, movement = InventoryBatch, InventoryMovement
    matching = select(batch.id).where(
        batch.organization_id == org_id, batch.store_id == store_id, visible
    )
    if query.after_batch_id is not None:
        matching = matching.where(batch.id > query.after_batch_id)
    if query.store_product_id is not None:
        matching = matching.where(batch.store_product_id == query.store_product_id)
    if query.batch_id is not None:
        matching = matching.where(batch.id == query.batch_id)
    candidates = matching.order_by(batch.id).limit(query.limit + 1).cte()
    page = select(candidates).order_by(candidates.c.id).limit(query.limit).cte()
    opening = movement.movement_type == "RECEIVE"
    ledger = func.coalesce(func.sum(movement.quantity_delta), 0)
    opening_count = func.count(movement.id).filter(opening)
    rows = (
        db.execute(
            select(
                batch.id.label("batch_id"),
                batch.store_product_id,
                batch.current_quantity.label("cached_quantity"),
                ledger.label("ledger_quantity"),
                (batch.current_quantity - ledger).label("difference"),
                opening_count.label("opening_movement_count"),
                (func.sum(movement.quantity_delta).filter(opening) != batch.initial_quantity).label(
                    "bad_opening"
                ),
                ((batch.status == "closed") != (batch.current_quantity == 0)).label(
                    "bad_lifecycle"
                ),
                (
                    select(func.count()).select_from(candidates).scalar_subquery() > query.limit
                ).label("has_more"),
            )
            .select_from(
                page.join(batch, page.c.id == batch.id).outerjoin(movement, MOVEMENT_BATCH)
            )
            .group_by(batch.id)
            .order_by(batch.id)
        )
        .mappings()
        .all()
    )
    items = []
    for row in rows:
        issues = []
        if row["difference"] != 0:
            issues.append("balance_mismatch")
        if row["opening_movement_count"] == 0:
            issues.append("missing_opening")
        if row["bad_opening"]:
            issues.append("opening_quantity_mismatch")
        if row["bad_lifecycle"]:
            issues.append("invalid_lifecycle")
        if issues or not query.mismatch_only:
            items.append(ReconciliationBatch.model_validate(dict(row, issues=issues)))
    return ReconciliationResponse(
        items=items,
        scanned_count=len(rows),
        next_after_batch_id=rows[-1]["batch_id"] if rows and rows[-1]["has_more"] else None,
    )


def store_snapshot(
    db: Session, org_id: UUID, store_id: UUID, today: date, window_days: int
) -> tuple[list[RowMapping], RowMapping]:
    batch = InventoryBatch
    scoped = (StoreProduct.organization_id == org_id, StoreProduct.store_id == store_id)
    positive = batch.current_quantity > 0
    can_sell = sellable(today)
    expired = batch.expiry_date < today
    quarantined = batch.status == "quarantined"
    near_expiry = near_sellable_expiry(today, window_days)
    value = acquisition_value()
    valuations = (
        select(
            InventoryReceipt.currency_code.label("currency"),
            batch.acquisition_cost_origin.label("origin"),
            func.count().label("positive_stock_batch_count"),
            func.count().filter(expired).label("expired_batch_count"),
            func.count().filter(near_expiry).label("near_expiry_batch_count"),
            func.sum(value).label("physical_acquisition_value"),
            func.coalesce(func.sum(value).filter(can_sell), 0).label("sellable_acquisition_value"),
            func.coalesce(func.sum(value).filter(expired), 0).label("expired_acquisition_value"),
            func.coalesce(func.sum(value).filter(quarantined), 0).label(
                "quarantined_acquisition_value"
            ),
            func.coalesce(func.sum(value).filter(near_expiry), 0).label(
                "near_expiry_acquisition_value"
            ),
        )
        .select_from(CATALOGUE.join(batch, BATCH_LISTING).join(InventoryReceipt, RECEIPT_BATCH))
        .where(*scoped, positive)
        .group_by(InventoryReceipt.currency_code, batch.acquisition_cost_origin)
    )
    listing_stock = (
        select(
            StoreProduct.reorder_point,
            func.coalesce(func.sum(batch.current_quantity).filter(can_sell), 0).label(
                "sellable_quantity"
            ),
        )
        .select_from(CATALOGUE.outerjoin(batch, BATCH_LISTING & positive))
        .where(*scoped, OPERATIONAL)
        .group_by(StoreProduct.id)
        .subquery()
    )
    quantity = listing_stock.c.sellable_quantity
    listing_counts = select(
        func.count().filter(quantity == 0).label("out_of_stock_listing_count"),
        func.count()
        .filter((quantity > 0) & (quantity <= listing_stock.c.reorder_point))
        .label("low_stock_listing_count"),
    ).select_from(listing_stock)
    return list(db.execute(valuations).mappings()), db.execute(listing_counts).mappings().one()
