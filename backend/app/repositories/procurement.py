from collections.abc import Sequence
from datetime import datetime
from decimal import Decimal
from typing import Any, Literal, cast
from uuid import UUID

from sqlalchemy import ColumnElement, Select, and_, func, select, true
from sqlalchemy.orm import Session

from app.models import (
    Category,
    InventoryBatch,
    Product,
    PurchaseOrder,
    PurchaseOrderItem,
    StoreProduct,
    Supplier,
    SupplierProduct,
)
from app.repositories.pages import Eligible, fetch_page, page_relation, page_sort, search
from app.schemas.procurement import (
    EligibleProductsQuery,
    EligibleSuppliersQuery,
    OrderDetailQuery,
    OrdersQuery,
    SuppliersQuery,
    TermsQuery,
)

OUTSTANDING = ("ordered", "partially_received")
OPEN = ("draft", *OUTSTANDING)
TERMINAL = ("received", "cancelled")

LINE_SCOPE = and_(
    PurchaseOrderItem.organization_id == PurchaseOrder.organization_id,
    PurchaseOrderItem.store_id == PurchaseOrder.store_id,
    PurchaseOrderItem.purchase_order_id == PurchaseOrder.id,
)


def clock(db: Session) -> datetime:
    return cast(datetime, db.execute(select(func.clock_timestamp())).scalar_one())


def supplier(
    db: Session,
    org_id: UUID,
    supplier_id: UUID,
    *,
    lock: Literal["share", "update"] | None = None,
) -> Supplier | None:
    statement = select(Supplier).where(
        Supplier.organization_id == org_id, Supplier.id == supplier_id
    )
    if lock:
        statement = statement.with_for_update(read=lock == "share").execution_options(
            populate_existing=True
        )
    return db.scalar(statement)


def terms_record(
    db: Session, org_id: UUID, supplier_id: UUID, terms_id: UUID, *, lock: bool = False
) -> SupplierProduct | None:
    statement = select(SupplierProduct).where(
        SupplierProduct.organization_id == org_id,
        SupplierProduct.supplier_id == supplier_id,
        SupplierProduct.id == terms_id,
    )
    if lock:
        statement = statement.with_for_update().execution_options(populate_existing=True)
    return db.scalar(statement)


def lock_terms(
    db: Session, org_id: UUID, supplier_id: UUID, product_ids: set[UUID]
) -> dict[UUID, SupplierProduct]:
    rows = db.scalars(
        select(SupplierProduct)
        .where(
            SupplierProduct.organization_id == org_id,
            SupplierProduct.supplier_id == supplier_id,
            SupplierProduct.product_id.in_(product_ids),
        )
        .order_by(SupplierProduct.id)
        .with_for_update(read=True)
        .execution_options(populate_existing=True)
    )
    return {row.product_id: row for row in rows}


def header_scope(org_id: UUID, store_id: UUID, order_id: UUID) -> ColumnElement[bool]:
    return and_(
        PurchaseOrder.organization_id == org_id,
        PurchaseOrder.store_id == store_id,
        PurchaseOrder.id == order_id,
    )


def header(
    db: Session, org_id: UUID, store_id: UUID, order_id: UUID, *, lock: bool = False
) -> PurchaseOrder | None:
    statement = select(PurchaseOrder).where(header_scope(org_id, store_id, order_id))
    if lock:
        statement = statement.with_for_update().execution_options(populate_existing=True)
    return db.scalar(statement)


def item_scope(order: PurchaseOrder) -> ColumnElement[bool]:
    return and_(
        PurchaseOrderItem.organization_id == order.organization_id,
        PurchaseOrderItem.store_id == order.store_id,
        PurchaseOrderItem.purchase_order_id == order.id,
    )


def items(
    db: Session,
    order: PurchaseOrder,
    *,
    item_id: UUID | None = None,
    lock: bool = False,
) -> list[PurchaseOrderItem]:
    statement = select(PurchaseOrderItem).where(item_scope(order)).order_by(PurchaseOrderItem.id)
    if item_id is not None:
        statement = statement.where(PurchaseOrderItem.id == item_id)
    if lock:
        statement = statement.with_for_update().execution_options(populate_existing=True)
    return list(db.scalars(statement))


def blocks_store(db: Session, org_id: UUID, store_id: UUID) -> bool:
    match = select(PurchaseOrder.id).where(
        PurchaseOrder.organization_id == org_id,
        PurchaseOrder.store_id == store_id,
        PurchaseOrder.status.in_(OPEN),
    )
    return bool(db.scalar(select(match.exists())))


def blocks_supplier(db: Session, org_id: UUID, supplier_id: UUID) -> bool:
    match = select(PurchaseOrder.id).where(
        PurchaseOrder.organization_id == org_id,
        PurchaseOrder.supplier_id == supplier_id,
        PurchaseOrder.status.in_(OUTSTANDING),
    )
    return bool(db.scalar(select(match.exists())))


def outstanding_items(
    db: Session,
    org_id: UUID,
    *,
    product_id: UUID | None = None,
    listing: StoreProduct | None = None,
) -> bool:
    match = (
        select(PurchaseOrderItem.id)
        .join(PurchaseOrder, LINE_SCOPE)
        .where(PurchaseOrderItem.organization_id == org_id, PurchaseOrder.status.in_(OUTSTANDING))
    )
    if listing is not None:
        match = match.where(
            PurchaseOrderItem.store_id == listing.store_id,
            PurchaseOrderItem.store_product_id == listing.id,
        )
    elif product_id is not None:
        match = match.where(PurchaseOrderItem.product_id == product_id)
    else:
        raise ValueError("Expected a product or listing")
    return bool(db.scalar(select(match.exists())))


PRODUCT_JOIN = and_(
    Product.organization_id == SupplierProduct.organization_id,
    Product.id == SupplierProduct.product_id,
)
CATEGORY_JOIN = and_(
    Category.organization_id == Product.organization_id, Category.id == Product.category_id
)
SUPPLIER_JOIN = and_(
    Supplier.organization_id == SupplierProduct.organization_id,
    Supplier.id == SupplierProduct.supplier_id,
)
LISTING_JOIN = and_(
    StoreProduct.organization_id == Product.organization_id, StoreProduct.product_id == Product.id
)


def purchases[Row: tuple[Any, ...]](
    statement: Select[Row], org_id: UUID, store_id: UUID
) -> Select[Row]:
    return (
        statement.select_from(SupplierProduct)
        .join(Supplier, SUPPLIER_JOIN)
        .join(Product, PRODUCT_JOIN)
        .join(Category, CATEGORY_JOIN)
        .join(StoreProduct, LISTING_JOIN)
        .where(
            SupplierProduct.organization_id == org_id,
            StoreProduct.store_id == store_id,
            Supplier.is_active,
            SupplierProduct.is_active,
            Product.is_active,
            Category.is_active,
            StoreProduct.is_active,
        )
    )


def has_eligible_product(db: Session, org_id: UUID, store_id: UUID, supplier_id: UUID) -> bool:
    statement = purchases(select(SupplierProduct.id), org_id, store_id)
    return bool(
        db.scalar(select(statement.where(SupplierProduct.supplier_id == supplier_id).exists()))
    )


def eligible_listings(
    db: Session, order: PurchaseOrder, listing_ids: set[UUID]
) -> dict[UUID, tuple[UUID, str]]:
    statement = purchases(
        select(StoreProduct.id, Product.id, Product.unit_of_measure),
        order.organization_id,
        order.store_id,
    ).where(SupplierProduct.supplier_id == order.supplier_id, StoreProduct.id.in_(listing_ids))
    return {
        listing_id: (product_id, unit) for listing_id, product_id, unit in db.execute(statement)
    }


def supplier_page(
    db: Session, org_id: UUID, query: SuppliersQuery, visible: ColumnElement[bool]
) -> tuple[list[Supplier], int]:
    sort = {"name": func.lower(Supplier.name), "created_at": Supplier.created_at}[query.sort]
    eligible: Eligible = select(Supplier.id, sort.label("sort_key")).where(
        Supplier.organization_id == org_id, visible
    )
    if query.status != "all":
        eligible = eligible.where(Supplier.is_active == (query.status == "active"))
    if query.q is not None:
        eligible = eligible.where(search(query.q, Supplier.name))
    return fetch_page(db, Supplier, Supplier.id, eligible, query)


def terms_page(
    db: Session,
    org_id: UUID,
    supplier_id: UUID,
    query: TermsQuery,
    visible: ColumnElement[bool],
) -> tuple[list[tuple[SupplierProduct, bool]], int]:
    sort = {
        "sku": Product.sku,
        "unit_cost": SupplierProduct.unit_cost,
        "lead_time_days": SupplierProduct.lead_time_days,
    }[query.sort]
    effective = and_(
        Supplier.is_active, SupplierProduct.is_active, Product.is_active, Category.is_active
    )
    eligible: Select[tuple[UUID, Any, bool]] = (
        select(SupplierProduct.id.label("id"), sort.label("sort_key"), effective.label("effective"))
        .join(Supplier, SUPPLIER_JOIN)
        .join(Product, PRODUCT_JOIN)
        .join(Category, CATEGORY_JOIN)
        .where(
            SupplierProduct.organization_id == org_id,
            SupplierProduct.supplier_id == supplier_id,
            visible,
        )
    )
    if query.status == "active":
        eligible = eligible.where(effective)
    elif query.status == "inactive":
        eligible = eligible.where(SupplierProduct.is_active.is_(False))
    if query.q is not None:
        eligible = eligible.where(search(query.q, Product.name, Product.sku))
    if query.product_id is not None:
        eligible = eligible.where(Product.id == query.product_id)
    page, total = page_relation(eligible, query)
    rows = db.execute(
        select(SupplierProduct, page.c.effective, total.c.total)
        .select_from(
            total.outerjoin(page, true()).outerjoin(
                SupplierProduct, SupplierProduct.id == page.c.id
            )
        )
        .order_by(page_sort(page, query), page.c.id)
    ).all()
    return [(record, flag) for record, flag, _ in rows if record is not None], cast(int, rows[0][2])


def terms_effective(db: Session, row: SupplierProduct) -> bool:
    statement = (
        select(SupplierProduct.id)
        .join(Supplier, SUPPLIER_JOIN)
        .join(Product, PRODUCT_JOIN)
        .join(Category, CATEGORY_JOIN)
        .where(
            SupplierProduct.organization_id == row.organization_id,
            SupplierProduct.supplier_id == row.supplier_id,
            SupplierProduct.id == row.id,
            SupplierProduct.is_active,
            Supplier.is_active,
            Product.is_active,
            Category.is_active,
        )
    )
    return bool(db.scalar(select(statement.exists())))


def eligible_supplier_page(
    db: Session,
    org_id: UUID,
    store_id: UUID,
    query: EligibleSuppliersQuery,
    visible: ColumnElement[bool],
) -> tuple[list[Supplier], int]:
    candidates = purchases(select(SupplierProduct.supplier_id), org_id, store_id)
    eligible: Eligible = select(Supplier.id, func.lower(Supplier.name).label("sort_key")).where(
        Supplier.organization_id == org_id, Supplier.id.in_(candidates), visible
    )
    if query.q is not None:
        eligible = eligible.where(search(query.q, Supplier.name))
    return fetch_page(db, Supplier, Supplier.id, eligible, query)


def eligible_product_page(
    db: Session,
    org_id: UUID,
    store_id: UUID,
    supplier_id: UUID,
    query: EligibleProductsQuery,
    visible: ColumnElement[bool],
) -> tuple[list[tuple[SupplierProduct, StoreProduct, Product]], int]:
    sort = {
        "sku": Product.sku,
        "unit_cost": SupplierProduct.unit_cost,
        "lead_time_days": SupplierProduct.lead_time_days,
    }[query.sort]
    eligible: Eligible = purchases(
        select(SupplierProduct.id, sort.label("sort_key")), org_id, store_id
    ).where(SupplierProduct.supplier_id == supplier_id, visible)
    if query.q is not None:
        eligible = eligible.where(search(query.q, Product.name, Product.sku))
    if query.product_id is not None:
        eligible = eligible.where(Product.id == query.product_id)
    page, total = page_relation(eligible, query)
    rows = db.execute(
        select(SupplierProduct, StoreProduct, Product, total.c.total)
        .select_from(
            total.outerjoin(page, true())
            .outerjoin(SupplierProduct, SupplierProduct.id == page.c.id)
            .outerjoin(Product, PRODUCT_JOIN)
            .outerjoin(StoreProduct, and_(LISTING_JOIN, StoreProduct.store_id == store_id))
        )
        .order_by(page_sort(page, query), page.c.id)
    ).all()
    return [
        (term, listing, product) for term, listing, product, _ in rows if term is not None
    ], cast(int, rows[0][3])


def count_and_amount() -> tuple[ColumnElement[int], ColumnElement[Decimal]]:
    count = select(func.count()).where(LINE_SCOPE).correlate(PurchaseOrder).scalar_subquery()
    amount = (
        select(
            func.coalesce(
                func.round(
                    func.sum(PurchaseOrderItem.ordered_quantity * PurchaseOrderItem.unit_cost), 4
                ),
                Decimal("0.0000"),
            )
        )
        .where(LINE_SCOPE)
        .correlate(PurchaseOrder)
        .scalar_subquery()
    )
    return count, amount


def summary(db: Session, order: PurchaseOrder) -> tuple[int, Decimal]:
    count, amount = count_and_amount()
    result = db.execute(
        select(count, amount)
        .select_from(PurchaseOrder)
        .where(header_scope(order.organization_id, order.store_id, order.id))
    ).one()
    item_count, total = result
    return item_count, total


def order_page(
    db: Session,
    org_id: UUID,
    store_id: UUID,
    query: OrdersQuery,
    visible: ColumnElement[bool],
    terminal_only: bool,
) -> tuple[list[tuple[PurchaseOrder, int, Decimal]], int]:
    sort = {
        "created_at": PurchaseOrder.created_at,
        "order_number": PurchaseOrder.order_number,
        "ordered_at": PurchaseOrder.ordered_at,
        "expected_delivery_date": PurchaseOrder.expected_delivery_date,
    }[query.sort]
    eligible: Eligible = select(PurchaseOrder.id, sort.label("sort_key")).where(
        PurchaseOrder.organization_id == org_id, PurchaseOrder.store_id == store_id, visible
    )
    if terminal_only:
        eligible = eligible.where(PurchaseOrder.status.in_(TERMINAL))
    if query.status is not None:
        eligible = eligible.where(PurchaseOrder.status == query.status)
    if query.supplier_id is not None:
        eligible = eligible.where(PurchaseOrder.supplier_id == query.supplier_id)
    if query.delivery_from is not None:
        eligible = eligible.where(PurchaseOrder.expected_delivery_date >= query.delivery_from)
    if query.delivery_to is not None:
        eligible = eligible.where(PurchaseOrder.expected_delivery_date <= query.delivery_to)
    if query.q is not None:
        eligible = eligible.where(search(query.q, PurchaseOrder.order_number))
    page, total = page_relation(eligible, query)
    count, amount = count_and_amount()
    rows = db.execute(
        select(PurchaseOrder, count, amount, total.c.total)
        .select_from(
            total.outerjoin(page, true()).outerjoin(PurchaseOrder, PurchaseOrder.id == page.c.id)
        )
        .order_by(page_sort(page, query), page.c.id)
    ).all()
    return [(order, n, value) for order, n, value, _ in rows if order is not None], cast(
        int, rows[0][3]
    )


def supplier_product_id() -> ColumnElement[UUID]:
    return (
        select(SupplierProduct.id)
        .where(
            SupplierProduct.organization_id == PurchaseOrderItem.organization_id,
            SupplierProduct.supplier_id == PurchaseOrderItem.supplier_id,
            SupplierProduct.product_id == PurchaseOrderItem.product_id,
        )
        .correlate(PurchaseOrderItem)
        .scalar_subquery()
    )


def order_detail(
    db: Session,
    org_id: UUID,
    store_id: UUID,
    order_id: UUID,
    query: OrderDetailQuery,
    visible: ColumnElement[bool],
    terminal_only: bool,
) -> Sequence[tuple[PurchaseOrder, int, Decimal, PurchaseOrderItem | None, UUID | None, Decimal]]:
    page = (
        select(PurchaseOrderItem.id)
        .where(
            PurchaseOrderItem.organization_id == org_id,
            PurchaseOrderItem.store_id == store_id,
            PurchaseOrderItem.purchase_order_id == order_id,
        )
        .order_by(PurchaseOrderItem.created_at, PurchaseOrderItem.id)
        .offset(query.offset)
        .limit(query.limit)
        .subquery()
    )
    count, amount = count_and_amount()
    received = (
        select(func.coalesce(func.sum(InventoryBatch.initial_quantity), Decimal("0.000")))
        .where(
            InventoryBatch.organization_id == PurchaseOrderItem.organization_id,
            InventoryBatch.store_id == PurchaseOrderItem.store_id,
            InventoryBatch.purchase_order_id == PurchaseOrderItem.purchase_order_id,
            InventoryBatch.purchase_order_item_id == PurchaseOrderItem.id,
        )
        .correlate(PurchaseOrderItem)
        .scalar_subquery()
    )
    statement = (
        select(PurchaseOrder, count, amount, PurchaseOrderItem, supplier_product_id(), received)
        .select_from(PurchaseOrder)
        .outerjoin(page, true())
        .outerjoin(PurchaseOrderItem, PurchaseOrderItem.id == page.c.id)
        .where(header_scope(org_id, store_id, order_id), visible)
        .order_by(PurchaseOrderItem.created_at, PurchaseOrderItem.id)
    )
    if terminal_only:
        statement = statement.where(PurchaseOrder.status.in_(TERMINAL))
    return db.execute(statement).tuples().all()
