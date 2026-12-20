from collections.abc import Sequence
from decimal import Decimal
from typing import Literal, cast
from uuid import UUID

from sqlalchemy import ColumnElement, and_, func, select, true
from sqlalchemy.orm import Session

from app.models import (
    Category,
    InventoryBatch,
    InventoryBatchLifecycleRequest,
    InventoryBatchStatusEvent,
    InventoryMovement,
    InventoryReceipt,
    Product,
    PurchaseOrder,
    PurchaseOrderItem,
    StoreProduct,
)
from app.repositories.pages import Eligible, fetch_page, page_relation, page_sort, search
from app.schemas.inventory import (
    BatchesQuery,
    MovementsQuery,
    ReceiptDetailQuery,
    ReceiptsQuery,
    StatusHistoryQuery,
)

RECEIPT_ORDER = and_(
    PurchaseOrder.organization_id == InventoryReceipt.organization_id,
    PurchaseOrder.store_id == InventoryReceipt.store_id,
    PurchaseOrder.id == InventoryReceipt.purchase_order_id,
)
RECEIPT_BATCH = and_(
    InventoryBatch.organization_id == InventoryReceipt.organization_id,
    InventoryBatch.store_id == InventoryReceipt.store_id,
    InventoryBatch.source_type == InventoryReceipt.source_type,
    InventoryBatch.receipt_id == InventoryReceipt.id,
)
BATCH_LISTING = and_(
    StoreProduct.organization_id == InventoryBatch.organization_id,
    StoreProduct.store_id == InventoryBatch.store_id,
    StoreProduct.id == InventoryBatch.store_product_id,
)
MOVEMENT_BATCH = and_(
    InventoryBatch.organization_id == InventoryMovement.organization_id,
    InventoryBatch.store_id == InventoryMovement.store_id,
    InventoryBatch.id == InventoryMovement.batch_id,
)


def existing_receipt(
    db: Session,
    org_id: UUID,
    store_id: UUID,
    actor: UUID,
    key: str,
    source: Literal["purchase_order", "opening_stock"] = "purchase_order",
) -> InventoryReceipt | None:
    return db.scalar(
        select(InventoryReceipt).where(
            InventoryReceipt.organization_id == org_id,
            InventoryReceipt.store_id == store_id,
            InventoryReceipt.received_by == actor,
            InventoryReceipt.source_type == source,
            InventoryReceipt.idempotency_key == key,
        )
    )


def order_has_receipts(db: Session, org_id: UUID, store_id: UUID, order_id: UUID) -> bool:
    return bool(
        db.scalar(
            select(
                select(InventoryReceipt.id)
                .where(
                    InventoryReceipt.organization_id == org_id,
                    InventoryReceipt.store_id == store_id,
                    InventoryReceipt.purchase_order_id == order_id,
                )
                .exists()
            )
        )
    )


def received_quantities(db: Session, order: PurchaseOrder) -> dict[UUID, Decimal]:
    statement = (
        select(
            InventoryBatch.purchase_order_item_id,
            func.sum(InventoryBatch.initial_quantity),
        )
        .where(
            InventoryBatch.organization_id == order.organization_id,
            InventoryBatch.store_id == order.store_id,
            InventoryBatch.purchase_order_id == order.id,
        )
        .group_by(InventoryBatch.purchase_order_item_id)
    )
    return {item_id: total for item_id, total in db.execute(statement) if item_id is not None}


def eligible_products(
    db: Session,
    order: PurchaseOrder,
    item_ids: set[UUID],
) -> dict[UUID, Product]:
    statement = (
        select(PurchaseOrderItem.id, Product)
        .join(
            StoreProduct,
            and_(
                StoreProduct.organization_id == PurchaseOrderItem.organization_id,
                StoreProduct.store_id == PurchaseOrderItem.store_id,
                StoreProduct.id == PurchaseOrderItem.store_product_id,
                StoreProduct.product_id == PurchaseOrderItem.product_id,
            ),
        )
        .join(
            Product,
            and_(
                Product.organization_id == StoreProduct.organization_id,
                Product.id == StoreProduct.product_id,
            ),
        )
        .join(
            Category,
            and_(
                Category.organization_id == Product.organization_id,
                Category.id == Product.category_id,
            ),
        )
        .where(
            PurchaseOrderItem.organization_id == order.organization_id,
            PurchaseOrderItem.store_id == order.store_id,
            PurchaseOrderItem.purchase_order_id == order.id,
            PurchaseOrderItem.id.in_(item_ids),
            StoreProduct.is_active,
            Product.is_active,
            Category.is_active,
        )
    )
    return {item_id: product for item_id, product in db.execute(statement)}


def has_stock(
    db: Session,
    org_id: UUID,
    *,
    store_id: UUID | None = None,
    listing_id: UUID | None = None,
    product_id: UUID | None = None,
    category_id: UUID | None = None,
) -> bool:
    statement = select(InventoryBatch.id).where(
        InventoryBatch.organization_id == org_id,
        InventoryBatch.current_quantity > 0,
    )
    if store_id is not None:
        statement = statement.where(InventoryBatch.store_id == store_id)
    if listing_id is not None:
        statement = statement.where(InventoryBatch.store_product_id == listing_id)
    if product_id is not None or category_id is not None:
        statement = statement.join(StoreProduct, BATCH_LISTING)
    if product_id is not None:
        statement = statement.where(StoreProduct.product_id == product_id)
    if category_id is not None:
        statement = statement.join(
            Product,
            and_(
                Product.organization_id == StoreProduct.organization_id,
                Product.id == StoreProduct.product_id,
            ),
        ).where(Product.category_id == category_id)
    return bool(db.scalar(select(statement.exists())))


def receipt_page(
    db: Session,
    org_id: UUID,
    store_id: UUID,
    query: ReceiptsQuery,
    visible: ColumnElement[bool],
) -> tuple[list[tuple[InventoryReceipt, str, int]], int]:
    eligible: Eligible = select(
        InventoryReceipt.id, InventoryReceipt.received_at.label("sort_key")
    ).where(
        InventoryReceipt.organization_id == org_id,
        InventoryReceipt.store_id == store_id,
        visible,
    )
    if query.purchase_order_id is not None:
        eligible = eligible.where(InventoryReceipt.purchase_order_id == query.purchase_order_id)
    if query.source_type is not None:
        eligible = eligible.where(InventoryReceipt.source_type == query.source_type)
    if query.received_from is not None:
        eligible = eligible.where(InventoryReceipt.received_at >= query.received_from)
    if query.received_to is not None:
        eligible = eligible.where(InventoryReceipt.received_at < query.received_to)
    if query.q is not None:
        eligible = eligible.outerjoin(PurchaseOrder, RECEIPT_ORDER).where(
            search(query.q, InventoryReceipt.delivery_reference, PurchaseOrder.order_number)
        )
    page, total = page_relation(eligible, query)
    count = select(func.count()).where(RECEIPT_BATCH).correlate(InventoryReceipt).scalar_subquery()
    rows = db.execute(
        select(InventoryReceipt, InventoryReceipt.currency_code, count, total.c.total)
        .select_from(
            total.outerjoin(page, true()).outerjoin(
                InventoryReceipt,
                InventoryReceipt.id == page.c.id,
            )
        )
        .order_by(page_sort(page, query), page.c.id)
    ).all()
    return [(row, currency, n) for row, currency, n, _ in rows if row is not None], cast(
        int, rows[0][3]
    )


def receipt_detail(
    db: Session,
    org_id: UUID,
    store_id: UUID,
    receipt_id: UUID,
    visible: ColumnElement[bool],
    query: ReceiptDetailQuery,
) -> Sequence[tuple[InventoryReceipt, str, int, InventoryBatch | None]]:
    page = (
        select(InventoryBatch.id)
        .where(
            InventoryBatch.organization_id == org_id,
            InventoryBatch.store_id == store_id,
            InventoryBatch.receipt_id == receipt_id,
        )
        .order_by(InventoryBatch.received_at, InventoryBatch.id)
        .offset(query.offset)
        .limit(query.limit)
        .subquery()
    )
    count = select(func.count()).where(RECEIPT_BATCH).correlate(InventoryReceipt).scalar_subquery()
    return (
        db.execute(
            select(InventoryReceipt, InventoryReceipt.currency_code, count, InventoryBatch)
            .select_from(InventoryReceipt)
            .outerjoin(page, true())
            .outerjoin(InventoryBatch, InventoryBatch.id == page.c.id)
            .where(
                InventoryReceipt.organization_id == org_id,
                InventoryReceipt.store_id == store_id,
                InventoryReceipt.id == receipt_id,
                visible,
            )
            .order_by(InventoryBatch.received_at, InventoryBatch.id)
        )
        .tuples()
        .all()
    )


def batch_page(
    db: Session,
    org_id: UUID,
    store_id: UUID,
    query: BatchesQuery,
    visible: ColumnElement[bool],
) -> tuple[list[InventoryBatch], int]:
    sort = {
        "received_at": InventoryBatch.received_at,
        "expiry_date": InventoryBatch.expiry_date,
        "batch_number": func.lower(InventoryBatch.batch_number),
    }[query.sort]
    eligible: Eligible = select(InventoryBatch.id, sort.label("sort_key")).where(
        InventoryBatch.organization_id == org_id,
        InventoryBatch.store_id == store_id,
        visible,
    )
    if query.product_id is not None:
        eligible = eligible.join(StoreProduct, BATCH_LISTING).where(
            StoreProduct.product_id == query.product_id
        )
    if query.q is not None:
        eligible = eligible.where(search(query.q, InventoryBatch.batch_number))
    filters = (
        (InventoryBatch.purchase_order_id, query.purchase_order_id),
        (InventoryBatch.source_type, query.source_type),
        (InventoryBatch.receipt_id, query.receipt_id),
        (InventoryBatch.store_product_id, query.store_product_id),
        (InventoryBatch.status, query.status),
    )
    for column, value in filters:
        if value is not None:
            eligible = eligible.where(column == value)
    if query.received_from is not None:
        eligible = eligible.where(InventoryBatch.received_at >= query.received_from)
    if query.received_to is not None:
        eligible = eligible.where(InventoryBatch.received_at < query.received_to)
    if query.expiry_from is not None:
        eligible = eligible.where(InventoryBatch.expiry_date >= query.expiry_from)
    if query.expiry_to is not None:
        eligible = eligible.where(InventoryBatch.expiry_date <= query.expiry_to)
    return fetch_page(db, InventoryBatch, InventoryBatch.id, eligible, query)


def batch_detail(
    db: Session,
    org_id: UUID,
    store_id: UUID,
    batch_id: UUID,
    visible: ColumnElement[bool],
) -> InventoryBatch | None:
    return db.scalar(
        select(InventoryBatch).where(
            InventoryBatch.organization_id == org_id,
            InventoryBatch.store_id == store_id,
            InventoryBatch.id == batch_id,
            visible,
        )
    )


def movement_page(
    db: Session,
    org_id: UUID,
    store_id: UUID,
    query: MovementsQuery,
    visible: ColumnElement[bool],
) -> tuple[list[InventoryMovement], int]:
    eligible: Eligible = (
        select(InventoryMovement.id, InventoryMovement.occurred_at.label("sort_key"))
        .join(InventoryBatch, MOVEMENT_BATCH)
        .where(
            InventoryMovement.organization_id == org_id,
            InventoryMovement.store_id == store_id,
            visible,
        )
    )
    if query.product_id is not None:
        eligible = eligible.join(StoreProduct, BATCH_LISTING).where(
            StoreProduct.product_id == query.product_id
        )
    if query.q is not None:
        eligible = eligible.where(search(query.q, InventoryBatch.batch_number))
    filters = (
        (InventoryMovement.batch_id, query.batch_id),
        (InventoryMovement.movement_type, query.movement_type),
        (InventoryBatch.source_type, query.source_type),
        (InventoryBatch.receipt_id, query.receipt_id),
        (InventoryBatch.purchase_order_id, query.purchase_order_id),
    )
    for column, value in filters:
        if value is not None:
            eligible = eligible.where(column == value)
    if query.occurred_from is not None:
        eligible = eligible.where(InventoryMovement.occurred_at >= query.occurred_from)
    if query.occurred_to is not None:
        eligible = eligible.where(InventoryMovement.occurred_at < query.occurred_to)
    return fetch_page(db, InventoryMovement, InventoryMovement.id, eligible, query)


def lock_listings(
    db: Session, org_id: UUID, store_id: UUID, ids: set[UUID]
) -> dict[UUID, StoreProduct]:
    statement = (
        select(StoreProduct)
        .where(
            StoreProduct.organization_id == org_id,
            StoreProduct.store_id == store_id,
            StoreProduct.id.in_(ids),
        )
        .order_by(StoreProduct.id)
        .with_for_update(of=StoreProduct, key_share=True)
        .execution_options(populate_existing=True)
    )
    return {listing.id: listing for listing in db.scalars(statement)}


def batch_listing_id(db: Session, org_id: UUID, store_id: UUID, batch_id: UUID) -> UUID | None:
    return db.scalar(
        select(InventoryBatch.store_product_id).where(
            InventoryBatch.organization_id == org_id,
            InventoryBatch.store_id == store_id,
            InventoryBatch.id == batch_id,
        )
    )


def lock_batches(
    db: Session, org_id: UUID, store_id: UUID, ids: set[UUID]
) -> dict[UUID, InventoryBatch]:
    statement = (
        select(InventoryBatch)
        .where(
            InventoryBatch.organization_id == org_id,
            InventoryBatch.store_id == store_id,
            InventoryBatch.id.in_(ids),
        )
        .order_by(InventoryBatch.id)
        .with_for_update(of=InventoryBatch)
        .execution_options(populate_existing=True)
    )
    return {batch.id: batch for batch in db.scalars(statement)}


def lock_batch(db: Session, org_id: UUID, store_id: UUID, batch_id: UUID) -> InventoryBatch | None:
    return db.scalar(
        select(InventoryBatch)
        .where(
            InventoryBatch.organization_id == org_id,
            InventoryBatch.store_id == store_id,
            InventoryBatch.id == batch_id,
        )
        .with_for_update(of=InventoryBatch)
        .execution_options(populate_existing=True)
    )


def existing_adjustment(
    db: Session, org_id: UUID, store_id: UUID, actor: UUID, key: str
) -> InventoryMovement | None:
    return db.scalar(
        select(InventoryMovement).where(
            InventoryMovement.organization_id == org_id,
            InventoryMovement.store_id == store_id,
            InventoryMovement.performed_by == actor,
            InventoryMovement.idempotency_key == key,
            InventoryMovement.movement_type.in_(("ADJUSTMENT_IN", "ADJUSTMENT_OUT")),
        )
    )


def existing_lifecycle(
    db: Session, org_id: UUID, store_id: UUID, actor: UUID, operation: str, key: str
) -> InventoryBatchLifecycleRequest | None:
    return db.scalar(
        select(InventoryBatchLifecycleRequest).where(
            InventoryBatchLifecycleRequest.organization_id == org_id,
            InventoryBatchLifecycleRequest.store_id == store_id,
            InventoryBatchLifecycleRequest.performed_by == actor,
            InventoryBatchLifecycleRequest.operation == operation,
            InventoryBatchLifecycleRequest.idempotency_key == key,
        )
    )


def next_status_sequence(db: Session, batch: InventoryBatch) -> int:
    sequence = db.scalar(
        select(func.max(InventoryBatchStatusEvent.sequence)).where(
            InventoryBatchStatusEvent.organization_id == batch.organization_id,
            InventoryBatchStatusEvent.store_id == batch.store_id,
            InventoryBatchStatusEvent.batch_id == batch.id,
        )
    )
    return (sequence or 0) + 1


def status_sequences(
    db: Session, org_id: UUID, store_id: UUID, batch_ids: set[UUID]
) -> dict[UUID, int]:
    event = InventoryBatchStatusEvent
    if not batch_ids:
        return {}
    statement = (
        select(event.batch_id, func.max(event.sequence))
        .where(
            event.organization_id == org_id,
            event.store_id == store_id,
            event.batch_id.in_(batch_ids),
        )
        .group_by(event.batch_id)
    )
    return {batch_id: sequence + 1 for batch_id, sequence in db.execute(statement)}


def listing_products(
    db: Session, org_id: UUID, store_id: UUID, listing_ids: set[UUID]
) -> dict[UUID, tuple[Product, bool]]:
    operational = StoreProduct.is_active & Product.is_active & Category.is_active
    statement = (
        select(StoreProduct.id, Product, operational)
        .join(
            Product,
            and_(
                Product.organization_id == StoreProduct.organization_id,
                Product.id == StoreProduct.product_id,
            ),
        )
        .join(
            Category,
            and_(
                Category.organization_id == Product.organization_id,
                Category.id == Product.category_id,
            ),
        )
        .where(
            StoreProduct.organization_id == org_id,
            StoreProduct.store_id == store_id,
            StoreProduct.id.in_(listing_ids),
        )
    )
    return {listing_id: (product, active) for listing_id, product, active in db.execute(statement)}


def status_events(
    db: Session,
    org_id: UUID,
    store_id: UUID,
    batch_id: UUID,
    visible: ColumnElement[bool],
    query: StatusHistoryQuery,
) -> tuple[list[InventoryBatchStatusEvent], int]:
    event = InventoryBatchStatusEvent
    matches = (
        select(event)
        .where(
            event.organization_id == org_id,
            event.store_id == store_id,
            event.batch_id == batch_id,
            visible,
        )
        .cte()
    )
    page = (
        select(matches)
        .order_by(matches.c.sequence.desc())
        .limit(query.limit)
        .offset(query.offset)
        .subquery()
    )
    total = select(func.count().label("count")).select_from(matches).subquery()
    rows = db.execute(
        select(event, total.c.count)
        .select_from(total.outerjoin(page, true()).outerjoin(event, event.id == page.c.id))
        .order_by(page.c.sequence.desc())
    ).all()
    return [row for row, _ in rows if row is not None], cast(int, rows[0][1])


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
