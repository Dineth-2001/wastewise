from uuid import UUID

from sqlalchemy import and_, false, func, select, true
from sqlalchemy.engine import RowMapping
from sqlalchemy.orm import Session

from app.models import (
    InventoryBatch,
    InventoryReceipt,
    PurchaseOrder,
    PurchaseOrderItem,
    StoreProduct,
    Supplier,
    SupplierProduct,
)
from app.repositories.inventory import RECEIPT_BATCH
from app.repositories.procurement import LINE_SCOPE, OUTSTANDING, purchases
from app.services.replenishment_policy import MAX_INCOMING_LINES, MAX_SUPPLIERS, SupplierTerms


def outstanding(db: Session, org: UUID, store: UUID, listing: UUID) -> list[RowMapping]:
    line, order, batch = PurchaseOrderItem, PurchaseOrder, InventoryBatch
    # The listing identifies one product, and an order has at most one line
    # per product. Probe that line for each eligible header before applying the cap.
    listing_item = (
        select(
            line.id,
            line.organization_id,
            line.store_id,
            line.store_product_id,
            line.purchase_order_id,
            line.supplier_id,
            line.ordered_quantity,
        )
        .where(LINE_SCOPE, line.supplier_id == order.supplier_id, line.store_product_id == listing)
        .correlate(order)
        .limit(1)
        .lateral()
    )
    open_lines = (
        select(*listing_item.c, order.expected_delivery_date, order.currency_code)
        .select_from(order)
        .join(listing_item, true())
        .where(
            order.organization_id == org,
            order.store_id == store,
            order.status.in_(OUTSTANDING),
        )
        .order_by(listing_item.c.id)
        .limit(MAX_INCOMING_LINES + 1)
        .cte("replenishment_open_lines")
        .prefix_with("MATERIALIZED", dialect="postgresql")
    )
    c = open_lines.c
    # Validate by primary key after finding each received batch. Keeping this
    # as a scalar lookup avoids rescanning receipts for each bounded line.
    matches_receipt = (
        select(
            and_(
                RECEIPT_BATCH,
                InventoryReceipt.source_type == "purchase_order",
                InventoryReceipt.purchase_order_id == c.purchase_order_id,
                InventoryReceipt.supplier_id == c.supplier_id,
                InventoryReceipt.currency_code == c.currency_code,
            )
        )
        .where(InventoryReceipt.id == batch.receipt_id)
        .limit(1)
        .correlate(batch, open_lines)
        .scalar_subquery()
    )
    received = (
        select(
            func.sum(batch.initial_quantity).label("quantity"),
            func.count().filter(~func.coalesce(matches_receipt, false())).label("invalid_receipts"),
        )
        .select_from(batch)
        .where(
            # Correlate the whole scoped key to the bounded line. Repeating the
            # request constants here led PostgreSQL to rescan the listing's batch
            # index for each line instead of probing the scoped order-item index.
            batch.organization_id == c.organization_id,
            batch.store_id == c.store_id,
            batch.store_product_id == c.store_product_id,
            batch.purchase_order_id == c.purchase_order_id,
            batch.purchase_order_item_id == c.id,
        )
        .correlate(open_lines)
        .lateral()
    )
    statement = (
        select(
            c.id.label("item_id"),
            c.expected_delivery_date.label("delivery_date"),
            c.currency_code.label("currency"),
            (c.ordered_quantity - func.coalesce(received.c.quantity, 0)).label("quantity"),
            func.coalesce(received.c.invalid_receipts, 0).label("invalid_receipts"),
        )
        .select_from(open_lines)
        .join(received, true())
        .order_by(c.id)
    )
    return list(db.execute(statement).mappings())


def eligible_suppliers(db: Session, org: UUID, store: UUID, listing: UUID) -> list[SupplierTerms]:
    terms = SupplierProduct
    statement = (
        purchases(
            select(
                Supplier.id,
                Supplier.name,
                terms.id,
                terms.lead_time_days,
                terms.minimum_order_quantity,
                terms.order_multiple,
                terms.unit_cost,
            ),
            org,
            store,
        )
        .where(StoreProduct.id == listing)
        .order_by(Supplier.id, terms.id)
        .limit(MAX_SUPPLIERS + 1)
    )
    return [SupplierTerms(*row) for row in db.execute(statement).tuples()]
