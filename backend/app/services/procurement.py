from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date, datetime
from decimal import Decimal
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

from pydantic import BaseModel
from sqlalchemy import ColumnElement
from sqlalchemy.orm import Session

from app.core.security import AuthSettings
from app.models import Product, PurchaseOrder, PurchaseOrderItem, Store, Supplier, SupplierProduct
from app.repositories import catalogue, organizations
from app.repositories import inventory as inventory_repo
from app.repositories import procurement as repo
from app.schemas.catalogue import Page, PageQuery
from app.schemas.procurement import (
    EligibleProduct,
    EligibleProductsQuery,
    EligibleSupplier,
    EligibleSuppliersQuery,
    ItemCreate,
    ItemPatch,
    ItemResponse,
    OrderCreate,
    OrderDetail,
    OrderDetailQuery,
    OrderItemProgress,
    OrderPatch,
    OrderResponse,
    OrdersQuery,
    SupplierCreate,
    SupplierPatch,
    SupplierResponse,
    SuppliersQuery,
    TermsCreate,
    TermsPatch,
    TermsQuery,
    TermsResponse,
)
from app.services.authorization import ORG, STORE, STORE_ALL, ScopeHidden
from app.services.catalogue_access import (
    CatalogueError,
    Conflict,
    apply_patch,
    mutation,
    scope,
)

COUNT_UNITS = {"each", "pack", "box"}


def found[T](row: T | None) -> T:
    if row is None:
        raise ScopeHidden
    return row


def response[R: BaseModel](schema: type[R], row: object, **extra: object) -> R:
    fields = {name: getattr(row, name) for name in schema.model_fields if name not in extra}
    return schema.model_validate(fields | extra)


def page[R](rows: list[R], total: int, query: PageQuery | OrderDetailQuery) -> Page[R]:
    return Page(items=rows, total=total, limit=query.limit, offset=query.offset)


def org_visibility(org_id: UUID, user_id: UUID, permission: str) -> ColumnElement[bool]:
    return organizations.active_org_grant(
        org_id, user_id, {role for role, grants in ORG.items() if permission in grants}
    )


def store_visibility(
    org_id: UUID, store_id: UUID, user_id: UUID, permission: str
) -> ColumnElement[bool]:
    return organizations.active_store_grant(
        org_id, store_id, user_id, {role for role, grants in STORE.items() if permission in grants}
    )


def list_suppliers(
    db: Session, user_id: UUID, org_id: UUID, query: SuppliersQuery
) -> Page[SupplierResponse]:
    scope(db, user_id, org_id).require_org("org.suppliers.read")
    rows, total = repo.supplier_page(
        db, org_id, query, org_visibility(org_id, user_id, "org.suppliers.read")
    )
    return page([SupplierResponse.model_validate(row) for row in rows], total, query)


def get_supplier(
    db: Session, user_id: UUID, org_id: UUID, supplier_id: UUID, include_inactive: bool
) -> SupplierResponse:
    scope(db, user_id, org_id).require_org("org.suppliers.read")
    row = found(repo.supplier(db, org_id, supplier_id))
    if not row.is_active and not include_inactive:
        raise ScopeHidden
    return SupplierResponse.model_validate(row)


def create_supplier(
    db: Session, cfg: AuthSettings, token: str, org_id: UUID, body: SupplierCreate
) -> SupplierResponse:
    with mutation(db, cfg, token, org_id, organization_lock="shared") as access:
        access.require_org("org.suppliers.write")
        row = Supplier(organization_id=org_id, **body.model_dump())
        db.add(row)
        db.flush()
        return SupplierResponse.model_validate(row)


def update_supplier(
    db: Session, cfg: AuthSettings, token: str, org_id: UUID, supplier_id: UUID, body: SupplierPatch
) -> SupplierResponse:
    with mutation(db, cfg, token, org_id, organization_lock="shared") as access:
        access.require_org("org.suppliers.write")
        row = found(repo.supplier(db, org_id, supplier_id, lock="update"))
        if not row.is_active:
            raise ScopeHidden
        apply_patch(row, body)
        db.flush()
        return SupplierResponse.model_validate(row)


def deactivate_supplier(
    db: Session, cfg: AuthSettings, token: str, org_id: UUID, supplier_id: UUID
) -> None:
    with mutation(db, cfg, token, org_id, organization_lock="shared") as access:
        access.require_org("org.suppliers.write")
        row = found(repo.supplier(db, org_id, supplier_id, lock="update"))
        if row.is_active and repo.blocks_supplier(db, org_id, supplier_id):
            raise Conflict("supplier_has_open_orders", "Supplier has outstanding purchase orders")
        row.is_active = False


def list_terms(
    db: Session, user_id: UUID, org_id: UUID, supplier_id: UUID, query: TermsQuery
) -> Page[TermsResponse]:
    scope(db, user_id, org_id).require_org("org.suppliers.read")
    supplier = found(repo.supplier(db, org_id, supplier_id))
    if not supplier.is_active and query.status == "active":
        raise ScopeHidden
    rows, total = repo.terms_page(
        db, org_id, supplier_id, query, org_visibility(org_id, user_id, "org.suppliers.read")
    )
    return page(
        [response(TermsResponse, row, is_eligible=effective) for row, effective in rows],
        total,
        query,
    )


def get_terms(
    db: Session,
    user_id: UUID,
    org_id: UUID,
    supplier_id: UUID,
    terms_id: UUID,
    include_inactive: bool,
) -> TermsResponse:
    scope(db, user_id, org_id).require_org("org.suppliers.read")
    row = found(repo.terms_record(db, org_id, supplier_id, terms_id))
    effective = repo.terms_effective(db, row)
    if not effective and not include_inactive:
        raise ScopeHidden
    return response(TermsResponse, row, is_eligible=effective)


def require_active_supplier(supplier: Supplier) -> None:
    if not supplier.is_active:
        raise Conflict("inactive_supplier", "Supplier is inactive")


def require_active_product(db: Session, org_id: UUID, product_id: UUID) -> Product:
    product = found(catalogue.product(db, org_id, product_id))
    category = found(catalogue.category(db, org_id, product.category_id))
    if not product.is_active or not category.is_active:
        raise Conflict("inactive_product", "Product is not eligible for purchasing")
    return product


def whole_unit(unit: str, *values: Decimal) -> bool:
    return unit not in COUNT_UNITS or all(v == v.to_integral_value() for v in values)


def check_configuration(unit: str, minimum: Decimal, multiple: Decimal) -> None:
    if not whole_unit(unit, minimum, multiple):
        raise CatalogueError(
            422, "invalid_order_terms", "Count-based units require whole ordering terms"
        )


def create_terms(
    db: Session, cfg: AuthSettings, token: str, org_id: UUID, supplier_id: UUID, body: TermsCreate
) -> TermsResponse:
    with mutation(db, cfg, token, org_id, organization_lock="shared") as access:
        access.require_org("org.suppliers.write")
        require_active_supplier(found(repo.supplier(db, org_id, supplier_id, lock="share")))
        product = require_active_product(db, org_id, body.product_id)
        check_configuration(
            product.unit_of_measure, body.minimum_order_quantity, body.order_multiple
        )
        row = SupplierProduct(organization_id=org_id, supplier_id=supplier_id, **body.model_dump())
        db.add(row)
        db.flush()
        return response(TermsResponse, row, is_eligible=True)


def update_terms(
    db: Session,
    cfg: AuthSettings,
    token: str,
    org_id: UUID,
    supplier_id: UUID,
    terms_id: UUID,
    body: TermsPatch,
) -> TermsResponse:
    with mutation(db, cfg, token, org_id, organization_lock="shared") as access:
        access.require_org("org.suppliers.write")
        require_active_supplier(found(repo.supplier(db, org_id, supplier_id, lock="share")))
        row = found(repo.terms_record(db, org_id, supplier_id, terms_id, lock=True))
        if not row.is_active:
            raise ScopeHidden
        product = require_active_product(db, org_id, row.product_id)
        apply_patch(row, body)
        check_configuration(product.unit_of_measure, row.minimum_order_quantity, row.order_multiple)
        db.flush()
        return response(TermsResponse, row, is_eligible=True)


def set_terms_active(
    db: Session,
    cfg: AuthSettings,
    token: str,
    org_id: UUID,
    supplier_id: UUID,
    terms_id: UUID,
    *,
    active: bool,
) -> TermsResponse:
    with mutation(db, cfg, token, org_id, organization_lock="shared") as access:
        access.require_org("org.suppliers.write")
        supplier = found(repo.supplier(db, org_id, supplier_id, lock="share"))
        row = found(repo.terms_record(db, org_id, supplier_id, terms_id, lock=True))
        if active:
            require_active_supplier(supplier)
            product = require_active_product(db, org_id, row.product_id)
            check_configuration(
                product.unit_of_measure, row.minimum_order_quantity, row.order_multiple
            )
        row.is_active = active
        db.flush()
        return response(TermsResponse, row, is_eligible=active)


def list_eligible_suppliers(
    db: Session, user_id: UUID, org_id: UUID, store_id: UUID, query: EligibleSuppliersQuery
) -> Page[EligibleSupplier]:
    access = scope(db, user_id, org_id, store_id)
    access.visible_store(organizations.store(db, org_id, store_id))
    access.require_store("store.procurement.write")
    rows, total = repo.eligible_supplier_page(
        db,
        org_id,
        store_id,
        query,
        store_visibility(org_id, store_id, user_id, "store.procurement.write"),
    )
    return page([EligibleSupplier.model_validate(row) for row in rows], total, query)


def list_eligible_products(
    db: Session,
    user_id: UUID,
    org_id: UUID,
    store_id: UUID,
    supplier_id: UUID,
    query: EligibleProductsQuery,
) -> Page[EligibleProduct]:
    access = scope(db, user_id, org_id, store_id)
    access.visible_store(organizations.store(db, org_id, store_id))
    access.require_store("store.procurement.write")
    if not repo.has_eligible_product(db, org_id, store_id, supplier_id):
        raise ScopeHidden
    rows, total = repo.eligible_product_page(
        db,
        org_id,
        store_id,
        supplier_id,
        query,
        store_visibility(org_id, store_id, user_id, "store.procurement.write"),
    )
    results = [
        response(
            EligibleProduct,
            term,
            supplier_product_id=term.id,
            store_product_id=listing.id,
            sku=product.sku,
            name=product.name,
            unit_of_measure=product.unit_of_measure,
        )
        for term, listing, product in rows
    ]
    return page(results, total, query)


def order_read_scope(
    db: Session, user_id: UUID, org_id: UUID, store_id: UUID, include_inactive: bool
) -> tuple[ColumnElement[bool], bool]:
    access = scope(db, user_id, org_id, store_id)
    if include_inactive:
        access.require_org("org.manage")
    row = access.visible_store(organizations.store(db, org_id, store_id), inspect=include_inactive)
    access.require_store("store.procurement.read")
    if not row.is_active:
        roles = {
            role
            for role, grants in ORG.items()
            if "org.manage" in grants
            and role == "organization_admin"
            and "store.procurement.read" in STORE_ALL
        }
        return organizations.active_org_grant(org_id, user_id, roles), True
    return store_visibility(org_id, store_id, user_id, "store.procurement.read"), False


def list_orders(
    db: Session, user_id: UUID, org_id: UUID, store_id: UUID, query: OrdersQuery
) -> Page[OrderResponse]:
    visible, terminal_only = order_read_scope(
        db, user_id, org_id, store_id, query.include_inactive_store
    )
    rows, total = repo.order_page(db, org_id, store_id, query, visible, terminal_only)
    return page(
        [response(OrderResponse, row, item_count=n, total=amount) for row, n, amount in rows],
        total,
        query,
    )


def get_order(
    db: Session,
    user_id: UUID,
    org_id: UUID,
    store_id: UUID,
    order_id: UUID,
    query: OrderDetailQuery,
) -> OrderDetail:
    visible, terminal_only = order_read_scope(
        db, user_id, org_id, store_id, query.include_inactive_store
    )
    rows = repo.order_detail(db, org_id, store_id, order_id, query, visible, terminal_only)
    if not rows:
        raise ScopeHidden
    header, n, amount, _, _, _ = rows[0]
    items = [
        response(
            OrderItemProgress,
            row,
            supplier_product_id=term_id,
            received_quantity=received,
            outstanding_quantity=row.ordered_quantity - received,
        )
        for _, _, _, row, term_id, received in rows
        if row is not None
    ]
    return response(OrderDetail, header, item_count=n, total=amount, items=page(items, n, query))


def summarize(db: Session, order: PurchaseOrder) -> OrderResponse:
    db.flush()
    n, amount = repo.summary(db, order)
    return response(OrderResponse, order, item_count=n, total=amount)


def check_delivery(delivery: date | None, timezone: str, now: datetime) -> None:
    if delivery is not None and delivery < now.astimezone(ZoneInfo(timezone)).date():
        raise CatalogueError(
            422, "invalid_delivery_date", "Delivery date is before the store's current date"
        )


def create_order(
    db: Session,
    cfg: AuthSettings,
    token: str,
    org_id: UUID,
    store_id: UUID,
    body: OrderCreate,
) -> OrderResponse:
    with mutation(db, cfg, token, org_id, store_id, organization_lock="shared") as access:
        store = access.visible_store(organizations.store(db, org_id, store_id))
        access.require_store("store.procurement.write")
        found(repo.supplier(db, org_id, body.supplier_id, lock="share"))
        if not repo.has_eligible_product(db, org_id, store_id, body.supplier_id):
            raise ScopeHidden
        check_delivery(body.expected_delivery_date, store.timezone, repo.clock(db))
        row_id = uuid4()
        row = PurchaseOrder(
            id=row_id,
            organization_id=org_id,
            store_id=store_id,
            supplier_id=body.supplier_id,
            created_by=access.user_id,
            order_number=f"PO-{row_id.hex.upper()}",
            currency_code=access.organization.currency_code,
            expected_delivery_date=body.expected_delivery_date,
        )
        db.add(row)
        return summarize(db, row)


@contextmanager
def order_mutation(
    db: Session,
    cfg: AuthSettings,
    token: str,
    org_id: UUID,
    store_id: UUID,
    order_id: UUID,
) -> Iterator[tuple[PurchaseOrder, Store, Supplier]]:
    with mutation(db, cfg, token, org_id, store_id, organization_lock="shared") as access:
        store = access.visible_store(organizations.store(db, org_id, store_id))
        access.require_store("store.procurement.read")
        existing = found(repo.header(db, org_id, store_id, order_id))
        access.require_store("store.procurement.write")
        supplier = found(repo.supplier(db, org_id, existing.supplier_id, lock="share"))
        order = found(repo.header(db, org_id, store_id, order_id, lock=True))
        yield order, store, supplier


def require_draft(order: PurchaseOrder) -> None:
    if order.status != "draft":
        raise Conflict("order_not_draft", "Only a draft order can be edited")


def update_order(
    db: Session,
    cfg: AuthSettings,
    token: str,
    org_id: UUID,
    store_id: UUID,
    order_id: UUID,
    body: OrderPatch,
) -> OrderResponse:
    with order_mutation(db, cfg, token, org_id, store_id, order_id) as (order, store, _):
        require_draft(order)
        check_delivery(body.expected_delivery_date, store.timezone, repo.clock(db))
        order.expected_delivery_date = body.expected_delivery_date
        return summarize(db, order)


def validate_quantity(quantity: Decimal, terms: SupplierProduct, unit: str) -> None:
    if (
        not whole_unit(unit, quantity, terms.minimum_order_quantity, terms.order_multiple)
        or quantity < terms.minimum_order_quantity
        or quantity % terms.order_multiple != 0
    ):
        raise Conflict(
            "quantity_outside_order_terms", "Quantity does not meet current ordering terms"
        )


def verify_quote(expected: Decimal | None, current: Decimal) -> None:
    if expected is not None and expected != current:
        raise Conflict("stale_unit_cost", "The supplier price changed")


def lock_line_terms(db: Session, order: PurchaseOrder, product_id: UUID) -> SupplierProduct:
    term = repo.lock_terms(db, order.organization_id, order.supplier_id, {product_id}).get(
        product_id
    )
    if term is None or not term.is_active:
        raise Conflict("item_not_eligible", "Item is not eligible for purchasing")
    return term


def line_unit(db: Session, order: PurchaseOrder, listing_id: UUID, product_id: UUID) -> str:
    selection = repo.eligible_listings(db, order, {listing_id}).get(listing_id)
    if selection is None or selection[0] != product_id:
        raise Conflict("item_not_eligible", "Item is not eligible for purchasing")
    return selection[1]


def create_item(
    db: Session,
    cfg: AuthSettings,
    token: str,
    org_id: UUID,
    store_id: UUID,
    order_id: UUID,
    body: ItemCreate,
) -> ItemResponse:
    with order_mutation(db, cfg, token, org_id, store_id, order_id) as (order, _, _):
        require_draft(order)
        listing = found(catalogue.listing(db, org_id, store_id, body.store_product_id))
        terms = lock_line_terms(db, order, listing.product_id)
        unit = line_unit(db, order, listing.id, listing.product_id)
        validate_quantity(body.ordered_quantity, terms, unit)
        verify_quote(body.expected_unit_cost, terms.unit_cost)
        item = PurchaseOrderItem(
            organization_id=org_id,
            store_id=store_id,
            supplier_id=order.supplier_id,
            purchase_order_id=order.id,
            store_product_id=listing.id,
            product_id=listing.product_id,
            ordered_quantity=body.ordered_quantity,
            unit_cost=terms.unit_cost,
        )
        db.add(item)
        db.flush()
        return response(ItemResponse, item, supplier_product_id=terms.id)


def scoped_item(
    db: Session, order: PurchaseOrder, item_id: UUID, *, lock: bool = False
) -> PurchaseOrderItem:
    rows = repo.items(db, order, item_id=item_id, lock=lock)
    if not rows:
        raise ScopeHidden
    return rows[0]


def update_item(
    db: Session,
    cfg: AuthSettings,
    token: str,
    org_id: UUID,
    store_id: UUID,
    order_id: UUID,
    item_id: UUID,
    body: ItemPatch,
) -> ItemResponse:
    with order_mutation(db, cfg, token, org_id, store_id, order_id) as (order, _, _):
        existing = scoped_item(db, order, item_id)
        require_draft(order)
        terms = lock_line_terms(db, order, existing.product_id)
        item = scoped_item(db, order, item_id, lock=True)
        unit = line_unit(db, order, item.store_product_id, item.product_id)
        quantity = item.ordered_quantity if body.ordered_quantity is None else body.ordered_quantity
        validate_quantity(quantity, terms, unit)
        verify_quote(body.accept_unit_cost, terms.unit_cost)
        item.ordered_quantity = quantity
        if body.accept_unit_cost is not None:
            item.unit_cost = terms.unit_cost
        db.flush()
        return response(ItemResponse, item, supplier_product_id=terms.id)


def remove_item(
    db: Session,
    cfg: AuthSettings,
    token: str,
    org_id: UUID,
    store_id: UUID,
    order_id: UUID,
    item_id: UUID,
) -> None:
    with order_mutation(db, cfg, token, org_id, store_id, order_id) as (order, _, _):
        item = scoped_item(db, order, item_id, lock=True)
        require_draft(order)
        db.delete(item)


def submit_order(
    db: Session, cfg: AuthSettings, token: str, org_id: UUID, store_id: UUID, order_id: UUID
) -> OrderResponse:
    with order_mutation(db, cfg, token, org_id, store_id, order_id) as (order, store, supplier):
        if order.status == "ordered":
            return summarize(db, order)
        require_draft(order)
        require_active_supplier(supplier)
        lines = repo.items(db, order)
        if not lines:
            raise Conflict("empty_order", "An order requires at least one item")
        terms = repo.lock_terms(db, org_id, order.supplier_id, {line.product_id for line in lines})
        lines = repo.items(db, order, lock=True)
        eligible = repo.eligible_listings(db, order, {line.store_product_id for line in lines})
        now = repo.clock(db)
        check_delivery(order.expected_delivery_date, store.timezone, now)
        for line in lines:
            term = terms.get(line.product_id)
            selection = eligible.get(line.store_product_id)
            if (
                term is None
                or not term.is_active
                or selection is None
                or selection[0] != line.product_id
            ):
                raise Conflict("item_not_eligible", "An item is no longer eligible for purchasing")
            validate_quantity(line.ordered_quantity, term, selection[1])
            verify_quote(line.unit_cost, term.unit_cost)
            line.minimum_order_quantity_snapshot = term.minimum_order_quantity
            line.order_multiple_snapshot = term.order_multiple
            line.lead_time_days_snapshot = term.lead_time_days
        order.ordered_at = now
        order.status = "ordered"
        return summarize(db, order)


def cancel_order(
    db: Session, cfg: AuthSettings, token: str, org_id: UUID, store_id: UUID, order_id: UUID
) -> OrderResponse:
    with order_mutation(db, cfg, token, org_id, store_id, order_id) as (order, _, _):
        if inventory_repo.order_has_receipts(db, org_id, store_id, order.id):
            raise Conflict("order_has_receipts", "An order with a receipt cannot be cancelled")
        if order.status == "cancelled":
            return summarize(db, order)
        if order.status not in {"draft", "ordered"}:
            raise Conflict(
                "order_cannot_be_cancelled", "Order cannot be cancelled in its current state"
            )
        order.cancelled_at = repo.clock(db)
        order.status = "cancelled"
        return summarize(db, order)
