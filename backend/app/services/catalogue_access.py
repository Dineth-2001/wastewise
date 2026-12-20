from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal
from uuid import UUID

import psycopg
from pydantic import BaseModel
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.security import AuthError, AuthSettings, decode
from app.models import Organization, Store
from app.repositories import organizations
from app.repositories.auth import lock_session, lock_user
from app.services.auth import authenticated, live
from app.services.authorization import ORG, STORE, STORE_ALL, Forbidden, ScopeHidden


class CatalogueError(Exception):
    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message


class Conflict(CatalogueError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(409, code, message)


UNIQUE_ERRORS = {
    "uq_waste_records_idempotency": (
        "idempotency_conflict",
        "This idempotency key was used for a different waste record",
    ),
    "uq_sales_idempotency": (
        "idempotency_conflict",
        "This idempotency key was used for a different sale",
    ),
    "uq_sales_number": (
        "sale_number_conflict",
        "The sales transaction number is already in use",
    ),
    "uq_inventory_movements_adjustment_key": (
        "idempotency_conflict",
        "This idempotency key was used for a different adjustment",
    ),
    "uq_inventory_lifecycle_requests_key": (
        "idempotency_conflict",
        "This idempotency key was used for a different lifecycle request",
    ),
    "uq_inventory_receipts_idempotency": (
        "idempotency_conflict",
        "This idempotency key was used for a different receipt",
    ),
    "uq_stores_organization_code": ("duplicate_store_code", "Store code already exists"),
    "uq_categories_organization_name": ("duplicate_category_name", "Category name already exists"),
    "uq_products_organization_sku": ("duplicate_sku", "Product SKU already exists"),
    "uq_store_products_store_product": ("duplicate_listing", "Store listing already exists"),
    "uq_suppliers_active_name": ("duplicate_supplier_name", "Active supplier name already exists"),
    "uq_supplier_products_relationship": (
        "duplicate_supplier_product",
        "Supplier product already exists",
    ),
    "uq_purchase_orders_store_number": (
        "duplicate_order_number",
        "Purchase order number already exists",
    ),
    "uq_purchase_order_items_product": ("duplicate_order_item", "Product is already on this order"),
}
REFERENCE_ERRORS = {
    "fk_products_organization_category",
    "fk_store_products_organization_store",
    "fk_store_products_organization_product",
    "fk_supplier_products_product",
    "fk_supplier_products_supplier",
    "fk_purchase_orders_store",
    "fk_purchase_orders_supplier",
    "fk_purchase_order_items_order",
    "fk_purchase_order_items_listing",
    "fk_purchase_order_items_supplier_product",
}
CHECK_ERRORS = {
    "ck_organizations_name_nonblank",
    "ck_organizations_business_type",
    "ck_stores_name_nonblank",
    "ck_stores_code_canonical",
    "ck_stores_timezone_nonblank",
    "ck_categories_name_nonblank",
    "ck_products_name_nonblank",
    "ck_products_sku_canonical",
    "ck_products_unit_of_measure",
    "ck_products_positive_shelf_life",
    "ck_store_products_selling_price",
    "ck_store_products_reorder_point",
    "ck_store_products_safety_stock",
    "ck_store_products_max_stock",
    "ck_store_products_max_stock_thresholds",
    "ck_suppliers_name",
    "ck_supplier_products_unit_cost",
    "ck_supplier_products_lead_time",
    "ck_supplier_products_min_qty",
    "ck_supplier_products_multiple",
    "ck_purchase_orders_delivery_date",
    "ck_purchase_order_items_qty",
    "ck_purchase_order_items_cost",
}


def translate_integrity(exc: IntegrityError) -> CatalogueError | ScopeHidden | None:
    if not isinstance(exc.orig, psycopg.Error):
        return None
    constraint = exc.orig.diag.constraint_name
    if exc.orig.sqlstate == "23505" and constraint in UNIQUE_ERRORS:
        return Conflict(*UNIQUE_ERRORS[constraint])
    if exc.orig.sqlstate == "23503" and constraint in REFERENCE_ERRORS:
        return ScopeHidden()
    if exc.orig.sqlstate == "23514" and constraint in CHECK_ERRORS:
        return CatalogueError(422, "invalid_request", "Values violate a resource constraint")
    return None


@dataclass(frozen=True)
class Access:
    organization: Organization
    org_role: str
    user_id: UUID
    store_role: str | None = None

    def allows_org(self, permission: str) -> bool:
        return permission in ORG.get(self.org_role, set())

    def require_org(self, permission: str) -> None:
        if not self.allows_org(permission):
            raise Forbidden

    def require_store(self, permission: str) -> None:
        if self.org_role == "organization_admin":
            allowed = STORE_ALL
        elif self.store_role is not None:
            allowed = STORE.get(self.store_role, frozenset())
        else:
            raise ScopeHidden
        if permission not in allowed:
            raise Forbidden

    def visible_store(self, store: Store | None, *, inspect: bool = False) -> Store:
        if store is None:
            raise ScopeHidden
        if inspect and self.allows_org("org.manage"):
            return store
        if not store.is_active:
            raise ScopeHidden
        self.require_store("store.read")
        return store


def scope(
    db: Session,
    user_id: UUID,
    org_id: UUID,
    store_id: UUID | None = None,
    *,
    lock: bool = False,
    organization_lock: Literal["shared", "exclusive"] = "exclusive",
) -> Access:
    org = (
        organizations.lock_shared_organization(db, org_id)
        if lock and organization_lock == "shared"
        else organizations.organization(db, org_id, lock=lock)
    )
    if org is None:
        raise ScopeHidden
    org_role = organizations.organization_membership(db, org_id, user_id, lock=lock)
    if org_role is None:
        raise ScopeHidden
    store_role = (
        organizations.store_membership(db, org_id, store_id, user_id, lock=lock)
        if store_id is not None and org_role != "organization_admin"
        else None
    )
    return Access(org, org_role, user_id, store_role)


@contextmanager
def mutation(
    db: Session,
    cfg: AuthSettings,
    token: str,
    org_id: UUID,
    store_id: UUID | None = None,
    *,
    organization_lock: Literal["shared", "exclusive"] = "exclusive",
) -> Iterator[Access]:
    try:
        current_user, current_session = authenticated(db, cfg, token)
        uid, sid = current_user.id, current_session.id
        # A preliminary membership test avoids taking write locks on a hidden tenant.
        if organizations.organization_membership(db, org_id, uid) is None:
            raise ScopeHidden
        user = lock_user(db, uid)
        record = lock_session(db, sid)
        if not live(user, record, datetime.now(UTC)):
            raise AuthError
        access = scope(db, uid, org_id, store_id, lock=True, organization_lock=organization_lock)
        decode(cfg, token)
        if not live(user, record, datetime.now(UTC)):
            raise AuthError
        yield access
        # Recheck time after target-row waits and after any flush performed by the service.
        db.flush()
        decode(cfg, token)
        if not live(user, record, datetime.now(UTC)):
            raise AuthError
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        translated = translate_integrity(exc)
        if translated is not None:
            raise translated from None
        raise
    except Exception:
        db.rollback()
        raise


def apply_patch(row: object, body: BaseModel) -> None:
    for name, value in body.model_dump(exclude_unset=True).items():
        setattr(row, name, value)
