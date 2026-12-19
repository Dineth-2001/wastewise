import hashlib
import json
from datetime import date, datetime
from decimal import Decimal
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

from sqlalchemy import ColumnElement, true
from sqlalchemy.orm import Session

from app.core.security import AuthSettings
from app.models import InventoryBatch, InventoryMovement, InventoryReceipt, Store
from app.repositories import inventory as repo
from app.repositories import organizations
from app.repositories import procurement as orders
from app.schemas.catalogue import Page
from app.schemas.inventory import (
    AcceptedBatch,
    BatchCreate,
    BatchesQuery,
    BatchResponse,
    MovementResponse,
    MovementsQuery,
    ReceiptAccepted,
    ReceiptCreate,
    ReceiptDetail,
    ReceiptDetailQuery,
    ReceiptResponse,
    ReceiptsQuery,
)
from app.services.auth import authenticated
from app.services.authorization import ORG, STORE_ALL, ScopeHidden
from app.services.catalogue_access import CatalogueError, Conflict, mutation, scope
from app.services.procurement import found, page, response, store_visibility, whole_unit

FINGERPRINT_VERSION = 1


def fingerprint(order_id: UUID, body: ReceiptCreate, version: int = FINGERPRINT_VERSION) -> bytes:
    if version != 1:
        raise RuntimeError("Unsupported receipt fingerprint version")
    items = []
    for item in sorted(body.items, key=lambda group: group.purchase_order_item_id):
        batches = [
            (
                batch.batch_number,
                format(batch.quantity, ".3f"),
                batch.manufactured_date.isoformat() if batch.manufactured_date else None,
                batch.expiry_date.isoformat() if batch.expiry_date else None,
            )
            for batch in item.batches
        ]
        batches.sort(key=lambda entry: (entry[0], entry[1], entry[2] or "", entry[3] or ""))
        items.append((str(item.purchase_order_item_id), batches))
    canonical = ("inventory.receive:v1", str(order_id), body.delivery_reference, body.notes, items)
    return hashlib.sha256(
        json.dumps(canonical, separators=(",", ":"), ensure_ascii=False).encode()
    ).digest()


def local_date(instant: datetime, timezone: str) -> date:
    return instant.astimezone(ZoneInfo(timezone)).date()


def validate_batch(batch: BatchCreate, unit: str, perishable: bool, today: date) -> None:
    if not whole_unit(unit, batch.quantity):
        raise CatalogueError(
            422, "invalid_receipt_quantity", "Count-based batches require whole quantities"
        )
    if batch.manufactured_date is not None and batch.manufactured_date > today:
        raise CatalogueError(
            422, "invalid_manufactured_date", "Manufacture date is after the receipt date"
        )
    if batch.expiry_date is None:
        if perishable:
            raise CatalogueError(
                422, "expiry_required", "Perishable products require an expiry date"
            )
    elif batch.expiry_date < today or (
        batch.manufactured_date is not None and batch.expiry_date < batch.manufactured_date
    ):
        raise CatalogueError(
            422, "invalid_expiry_date", "Expiry date precedes receipt or manufacture"
        )


def write_batches(
    db: Session,
    receipt: InventoryReceipt,
    batches: list[InventoryBatch],
) -> None:
    db.add_all(batches)
    db.flush()
    db.add_all(
        [
            InventoryMovement(
                organization_id=receipt.organization_id,
                store_id=receipt.store_id,
                batch_id=batch.id,
                movement_type="RECEIVE",
                quantity_delta=batch.initial_quantity,
                performed_by=receipt.received_by,
                occurred_at=receipt.received_at,
            )
            for batch in batches
        ]
    )
    db.flush()


def accepted(db: Session, receipt: InventoryReceipt) -> ReceiptAccepted:
    rows = repo.receipt_detail(
        db,
        receipt.organization_id,
        receipt.store_id,
        receipt.id,
        true(),
        ReceiptDetailQuery(limit=100),
    )
    row, currency, count, _ = rows[0]
    return response(
        ReceiptAccepted,
        row,
        currency_code=currency,
        batch_count=count,
        batches=[
            AcceptedBatch.model_validate(batch) for _, _, _, batch in rows if batch is not None
        ],
    )


def receive(
    db: Session,
    cfg: AuthSettings,
    token: str,
    org_id: UUID,
    store_id: UUID,
    order_id: UUID,
    key: str,
    body: ReceiptCreate,
) -> tuple[ReceiptAccepted, bool]:
    with mutation(db, cfg, token, org_id, store_id, organization_lock="shared") as access:
        store = access.visible_store(organizations.store(db, org_id, store_id))
        access.require_store("store.inventory.receive")
        order = found(orders.header(db, org_id, store_id, order_id, lock=True))
        authenticated(db, cfg, token)
        existing = repo.existing_receipt(db, org_id, store_id, access.user_id, key)
        if existing is not None:
            if existing.request_fingerprint != fingerprint(
                order_id, body, existing.fingerprint_version
            ):
                raise Conflict(
                    "idempotency_conflict", "This idempotency key was used for a different receipt"
                )
            return accepted(db, existing), True
        if order.status not in {"ordered", "partially_received"}:
            raise Conflict("order_not_receivable", "Order cannot receive another delivery")

        lines = {line.id: line for line in orders.items(db, order)}
        received = repo.received_quantities(db, order)
        products = repo.eligible_products(
            db, order, {item.purchase_order_item_id for item in body.items}
        )
        now = orders.clock(db)
        today = local_date(now, store.timezone)
        receipt = InventoryReceipt(
            id=uuid4(),
            organization_id=org_id,
            store_id=store_id,
            purchase_order_id=order.id,
            supplier_id=order.supplier_id,
            received_by=access.user_id,
            received_at=now,
            delivery_reference=body.delivery_reference,
            notes=body.notes,
            idempotency_key=key,
            request_fingerprint=fingerprint(order_id, body),
            fingerprint_version=FINGERPRINT_VERSION,
        )
        batches = []
        for group in body.items:
            line = found(lines.get(group.purchase_order_item_id))
            product = products.get(line.id)
            if product is None:
                raise Conflict(
                    "receipt_item_inactive", "Order item has an inactive inventory resource"
                )
            cumulative = received.get(line.id, Decimal(0)) + sum(
                (batch.quantity for batch in group.batches), Decimal(0)
            )
            if cumulative > line.ordered_quantity:
                raise Conflict("over_receiving", "Receipt exceeds the outstanding order quantity")
            received[line.id] = cumulative
            for batch in group.batches:
                validate_batch(batch, product.unit_of_measure, product.is_perishable, today)
                batches.append(
                    InventoryBatch(
                        organization_id=org_id,
                        store_id=store_id,
                        purchase_order_id=order.id,
                        purchase_order_item_id=line.id,
                        store_product_id=line.store_product_id,
                        receipt_id=receipt.id,
                        batch_number=batch.batch_number,
                        initial_quantity=batch.quantity,
                        current_quantity=batch.quantity,
                        unit_cost=line.unit_cost,
                        manufactured_date=batch.manufactured_date,
                        expiry_date=batch.expiry_date,
                        received_at=now,
                    )
                )

        order.status = (
            "received"
            if all(
                received.get(line.id, Decimal(0)) == line.ordered_quantity
                for line in lines.values()
            )
            else "partially_received"
        )
        receipt.order_status_after = order.status
        db.add(receipt)
        db.flush()
        write_batches(db, receipt, batches)
        return accepted(db, receipt), False


def read_scope(
    db: Session,
    user_id: UUID,
    org_id: UUID,
    store_id: UUID,
    historical: bool,
) -> tuple[Store, ColumnElement[bool]]:
    access = scope(db, user_id, org_id, store_id)
    if historical:
        access.require_org("org.manage")
    store = access.visible_store(organizations.store(db, org_id, store_id), inspect=historical)
    access.require_store("store.inventory.read")
    if store.is_active:
        visible = store_visibility(org_id, store_id, user_id, "store.inventory.read")
    else:
        roles = {
            role
            for role, grants in ORG.items()
            if "org.manage" in grants
            and role == "organization_admin"
            and "store.inventory.read" in STORE_ALL
        }
        visible = organizations.active_org_grant(org_id, user_id, roles)
    return store, visible


def list_receipts(
    db: Session,
    user_id: UUID,
    org_id: UUID,
    store_id: UUID,
    query: ReceiptsQuery,
) -> Page[ReceiptResponse]:
    _, visible = read_scope(db, user_id, org_id, store_id, query.include_inactive_store)
    rows, total = repo.receipt_page(db, org_id, store_id, query, visible)
    return page(
        [
            response(ReceiptResponse, row, currency_code=currency, batch_count=count)
            for row, currency, count in rows
        ],
        total,
        query,
    )


def present_batch(row: InventoryBatch, today: date) -> BatchResponse:
    return response(
        BatchResponse, row, is_expired=row.expiry_date is not None and row.expiry_date < today
    )


def get_receipt(
    db: Session,
    user_id: UUID,
    org_id: UUID,
    store_id: UUID,
    receipt_id: UUID,
    query: ReceiptDetailQuery,
) -> ReceiptDetail:
    store, visible = read_scope(db, user_id, org_id, store_id, query.include_inactive_store)
    rows = repo.receipt_detail(db, org_id, store_id, receipt_id, visible, query)
    if not rows:
        raise ScopeHidden
    row, currency, count, _ = rows[0]
    today = local_date(orders.clock(db), store.timezone)
    batches = [present_batch(batch, today) for _, _, _, batch in rows if batch is not None]
    return response(
        ReceiptDetail,
        row,
        currency_code=currency,
        batch_count=count,
        batches=Page(items=batches, total=count, limit=query.limit, offset=query.offset),
    )


def list_batches(
    db: Session,
    user_id: UUID,
    org_id: UUID,
    store_id: UUID,
    query: BatchesQuery,
) -> Page[BatchResponse]:
    store, visible = read_scope(db, user_id, org_id, store_id, query.include_inactive_store)
    rows, total = repo.batch_page(db, org_id, store_id, query, visible)
    today = local_date(orders.clock(db), store.timezone)
    return page([present_batch(row, today) for row in rows], total, query)


def get_batch(
    db: Session,
    user_id: UUID,
    org_id: UUID,
    store_id: UUID,
    batch_id: UUID,
    historical: bool,
) -> BatchResponse:
    store, visible = read_scope(db, user_id, org_id, store_id, historical)
    row = found(repo.batch_detail(db, org_id, store_id, batch_id, visible))
    return present_batch(row, local_date(orders.clock(db), store.timezone))


def list_movements(
    db: Session,
    user_id: UUID,
    org_id: UUID,
    store_id: UUID,
    query: MovementsQuery,
) -> Page[MovementResponse]:
    _, visible = read_scope(db, user_id, org_id, store_id, query.include_inactive_store)
    rows, total = repo.movement_page(db, org_id, store_id, query, visible)
    return page([MovementResponse.model_validate(row) for row in rows], total, query)
