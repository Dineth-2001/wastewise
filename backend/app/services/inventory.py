import hashlib
import json
from datetime import date, datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

from sqlalchemy import ColumnElement, true
from sqlalchemy.orm import Session

from app.core.security import AuthSettings
from app.models import (
    InventoryBatch,
    InventoryBatchLifecycleRequest,
    InventoryBatchStatusEvent,
    InventoryMovement,
    InventoryReceipt,
    Product,
    Store,
    StoreProduct,
)
from app.repositories import inventory as repo
from app.repositories import inventory_reports, organizations
from app.repositories import procurement as orders
from app.schemas.catalogue import Page
from app.schemas.inventory import (
    AcceptedBatch,
    AdjustmentAccepted,
    AdjustmentCreate,
    BatchCreate,
    BatchesQuery,
    BatchHistory,
    BatchResponse,
    ExpiringBatch,
    ExpiringQuery,
    InventoryReceiptResponse,
    InventoryReport,
    LifecycleOperation,
    LifecycleResponse,
    MovementHistoryResponse,
    MovementsQuery,
    OpeningStockAccepted,
    OpeningStockCreate,
    QuarantineCreate,
    ReceiptAccepted,
    ReceiptCreate,
    ReceiptDetail,
    ReceiptDetailQuery,
    ReceiptsQuery,
    ReconciliationQuery,
    ReconciliationResponse,
    ReleaseCreate,
    StatusEventResponse,
    StatusHistoryQuery,
    SummaryListing,
    SummaryQuery,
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


def validate_batch(
    batch: BatchCreate, unit: str, perishable: bool, today: date, *, opening_stock: bool = False
) -> None:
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
    elif (not opening_stock and batch.expiry_date < today) or (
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
        lock_inventory_listings(
            db,
            org_id,
            store_id,
            {found(lines.get(item.purchase_order_item_id)).store_product_id for item in body.items},
        )
        authenticated(db, cfg, token)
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
            source_type="purchase_order",
            currency_code=order.currency_code,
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
                        source_type="purchase_order",
                        acquisition_cost_origin="purchase_order",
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
) -> Page[InventoryReceiptResponse]:
    _, visible = read_scope(db, user_id, org_id, store_id, query.include_inactive_store)
    rows, total = repo.receipt_page(db, org_id, store_id, query, visible)
    return page(
        [
            response(InventoryReceiptResponse, row, currency_code=currency, batch_count=count)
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
) -> Page[MovementHistoryResponse]:
    _, visible = read_scope(db, user_id, org_id, store_id, query.include_inactive_store)
    rows, total = repo.movement_page(db, org_id, store_id, query, visible)
    return page([MovementHistoryResponse.model_validate(row) for row in rows], total, query)


MAX_BALANCE = Decimal("99999999999.999")


def operation_fingerprint(version: int, operation: str, *fields: object) -> bytes:
    if version != 1:
        raise RuntimeError("Unsupported inventory operation fingerprint version")
    data = (operation, version, *fields)
    return hashlib.sha256(
        json.dumps(data, separators=(",", ":"), ensure_ascii=False).encode()
    ).digest()


def opening_fingerprint(body: OpeningStockCreate, version: int = FINGERPRINT_VERSION) -> bytes:
    items = [
        (
            str(item.store_product_id),
            sorted(
                (
                    batch.batch_number,
                    format(batch.quantity, ".3f"),
                    format(batch.unit_cost, ".4f"),
                    batch.cost_origin,
                    batch.manufactured_date.isoformat() if batch.manufactured_date else "",
                    batch.expiry_date.isoformat() if batch.expiry_date else "",
                )
                for batch in item.batches
            ),
        )
        for item in sorted(body.items, key=lambda group: group.store_product_id)
    ]
    return operation_fingerprint(
        version, "inventory.opening_stock", body.delivery_reference, body.notes, items
    )


def same_fingerprint(stored: bytes | None, supplied: bytes) -> None:
    if stored != supplied:
        raise Conflict(
            "idempotency_conflict", "This idempotency key was used for a different request"
        )


def operational_product(products: dict[UUID, tuple[Product, bool]], listing_id: UUID) -> Product:
    product, active = found(products.get(listing_id))
    if not active:
        raise Conflict(
            "inactive_inventory_resource", "Inventory requires an active listing and catalogue"
        )
    return product


def opening_accepted(db: Session, receipt: InventoryReceipt) -> OpeningStockAccepted:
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
        OpeningStockAccepted,
        row,
        currency_code=currency,
        batch_count=count,
        batches=[
            BatchHistory.model_validate(batch) for _, _, _, batch in rows if batch is not None
        ],
    )


def opening_stock(
    db: Session,
    cfg: AuthSettings,
    token: str,
    org_id: UUID,
    store_id: UUID,
    key: str,
    body: OpeningStockCreate,
) -> tuple[OpeningStockAccepted, bool]:
    with mutation(db, cfg, token, org_id, store_id, organization_lock="shared") as access:
        store = access.visible_store(organizations.store(db, org_id, store_id))
        access.require_store("store.inventory.adjust")
        existing = repo.existing_receipt(db, org_id, store_id, access.user_id, key, "opening_stock")
        if existing is not None:
            same_fingerprint(
                existing.request_fingerprint,
                opening_fingerprint(body, existing.fingerprint_version),
            )
            return opening_accepted(db, existing), True
        lock_inventory_listings(
            db, org_id, store_id, {item.store_product_id for item in body.items}
        )
        authenticated(db, cfg, token)
        products = repo.listing_products(
            db, org_id, store_id, {item.store_product_id for item in body.items}
        )
        now = orders.clock(db)
        today = local_date(now, store.timezone)
        receipt = InventoryReceipt(
            id=uuid4(),
            organization_id=org_id,
            store_id=store_id,
            source_type="opening_stock",
            currency_code=access.organization.currency_code,
            received_at=now,
            received_by=access.user_id,
            delivery_reference=body.delivery_reference,
            notes=body.notes,
            idempotency_key=key,
            request_fingerprint=opening_fingerprint(body),
            fingerprint_version=FINGERPRINT_VERSION,
        )
        batches = []
        for item in body.items:
            product = operational_product(products, item.store_product_id)
            for batch in item.batches:
                validate_batch(
                    batch, product.unit_of_measure, product.is_perishable, today, opening_stock=True
                )
                batches.append(
                    InventoryBatch(
                        organization_id=org_id,
                        store_id=store_id,
                        receipt_id=receipt.id,
                        source_type="opening_stock",
                        store_product_id=item.store_product_id,
                        acquisition_cost_origin=batch.cost_origin,
                        batch_number=batch.batch_number,
                        initial_quantity=batch.quantity,
                        current_quantity=batch.quantity,
                        unit_cost=batch.unit_cost,
                        received_at=now,
                        manufactured_date=batch.manufactured_date,
                        expiry_date=batch.expiry_date,
                    )
                )
        db.add(receipt)
        db.flush()
        write_batches(db, receipt, batches)
        return opening_accepted(db, receipt), False


def lock_inventory_listings(
    db: Session, org_id: UUID, store_id: UUID, ids: set[UUID]
) -> dict[UUID, StoreProduct]:
    listings = repo.lock_listings(db, org_id, store_id, ids)
    if listings.keys() != ids:
        raise ScopeHidden
    return listings


def lock_inventory_batch(
    db: Session, org_id: UUID, store_id: UUID, batch_id: UUID
) -> InventoryBatch:
    listing_id = found(repo.batch_listing_id(db, org_id, store_id, batch_id))
    lock_inventory_listings(db, org_id, store_id, {listing_id})
    batch = found(repo.lock_batch(db, org_id, store_id, batch_id))
    if batch.store_product_id != listing_id:
        raise Conflict("invalid_inventory_state", "The inventory batch scope changed")
    return batch


def change_status(
    db: Session,
    batch: InventoryBatch,
    status: str,
    reason: str,
    notes: str | None,
    actor: UUID,
    now: datetime,
    *,
    sequence: int | None = None,
) -> InventoryBatchStatusEvent:
    event = InventoryBatchStatusEvent(
        id=uuid4(),
        organization_id=batch.organization_id,
        store_id=batch.store_id,
        batch_id=batch.id,
        sequence=repo.next_status_sequence(db, batch) if sequence is None else sequence,
        previous_status=batch.status,
        new_status=status,
        reason=reason,
        notes=notes,
        performed_by=actor,
        occurred_at=now,
    )
    batch.status = status
    batch.updated_at = now
    db.add(event)
    return event


def adjustment_fingerprint(
    batch_id: UUID, body: AdjustmentCreate, version: int = FINGERPRINT_VERSION
) -> bytes:
    return operation_fingerprint(
        version,
        "inventory.adjustment",
        str(batch_id),
        format(body.quantity_delta, ".3f"),
        format(body.expected_current_quantity, ".3f"),
        body.reason,
        body.notes,
    )


def adjust(
    db: Session,
    cfg: AuthSettings,
    token: str,
    org_id: UUID,
    store_id: UUID,
    batch_id: UUID,
    key: str,
    body: AdjustmentCreate,
) -> tuple[AdjustmentAccepted, bool]:
    with mutation(db, cfg, token, org_id, store_id, organization_lock="shared") as access:
        access.visible_store(organizations.store(db, org_id, store_id))
        access.require_store("store.inventory.adjust")
        batch = lock_inventory_batch(db, org_id, store_id, batch_id)
        authenticated(db, cfg, token)
        existing = repo.existing_adjustment(db, org_id, store_id, access.user_id, key)
        if existing is not None:
            if existing.fingerprint_version is None:
                raise RuntimeError("Adjustment has no fingerprint version")
            same_fingerprint(
                existing.request_fingerprint,
                adjustment_fingerprint(batch_id, body, existing.fingerprint_version),
            )
            return AdjustmentAccepted.model_validate(existing), True

        products = repo.listing_products(db, org_id, store_id, {batch.store_product_id})
        product = operational_product(products, batch.store_product_id)
        if batch.status == "closed":
            raise Conflict("invalid_batch_transition", "Closed batches cannot be adjusted")
        before = batch.current_quantity
        if body.expected_current_quantity != before:
            raise Conflict("stale_inventory_balance", "The current batch quantity has changed")
        delta = body.quantity_delta
        if not whole_unit(product.unit_of_measure, delta):
            raise CatalogueError(
                422, "invalid_adjustment_quantity", "Count-based batches require whole quantities"
            )
        after = before + delta
        if after < 0:
            raise Conflict("insufficient_physical_stock", "Adjustment exceeds physical stock")
        if after > MAX_BALANCE:
            raise Conflict("inventory_quantity_limit", "Adjustment exceeds the supported balance")
        now = orders.clock(db)
        batch.current_quantity = after
        batch.updated_at = now
        if after == 0:
            change_status(db, batch, "closed", "zero_balance", None, access.user_id, now)
        movement = InventoryMovement(
            organization_id=org_id,
            store_id=store_id,
            batch_id=batch.id,
            movement_type="ADJUSTMENT_IN" if delta > 0 else "ADJUSTMENT_OUT",
            quantity_delta=delta,
            quantity_before=before,
            quantity_after=after,
            status_after=batch.status,
            reason=body.reason,
            notes=body.notes,
            performed_by=access.user_id,
            occurred_at=now,
            idempotency_key=key,
            request_fingerprint=adjustment_fingerprint(batch_id, body),
            fingerprint_version=FINGERPRINT_VERSION,
        )
        db.add(movement)
        db.flush()
        return AdjustmentAccepted.model_validate(movement), False


def lifecycle_result(db: Session, request: InventoryBatchLifecycleRequest) -> LifecycleResponse:
    event = (
        db.get(InventoryBatchStatusEvent, request.status_event_id)
        if request.status_event_id
        else None
    )
    return response(
        LifecycleResponse, request, changed=request.status_event_id is not None, event=event
    )


def lifecycle(
    db: Session,
    cfg: AuthSettings,
    token: str,
    org_id: UUID,
    store_id: UUID,
    batch_id: UUID,
    operation: LifecycleOperation,
    key: str,
    body: QuarantineCreate | ReleaseCreate,
) -> LifecycleResponse:
    previous: Literal["available", "quarantined"] = (
        "available" if operation == "quarantine" else "quarantined"
    )
    resulting: Literal["available", "quarantined"] = (
        "quarantined" if operation == "quarantine" else "available"
    )
    with mutation(db, cfg, token, org_id, store_id, organization_lock="shared") as access:
        store = access.visible_store(organizations.store(db, org_id, store_id))
        access.require_store("store.inventory.adjust")
        batch = lock_inventory_batch(db, org_id, store_id, batch_id)
        authenticated(db, cfg, token)
        existing = repo.existing_lifecycle(db, org_id, store_id, access.user_id, operation, key)
        version = existing.fingerprint_version if existing else FINGERPRINT_VERSION
        request_hash = operation_fingerprint(
            version, operation, str(org_id), str(store_id), str(batch_id), body.reason, body.notes
        )
        if existing is not None:
            same_fingerprint(existing.request_fingerprint, request_hash)
            return lifecycle_result(db, existing)

        products = repo.listing_products(db, org_id, store_id, {batch.store_product_id})
        operational_product(products, batch.store_product_id)
        if batch.status not in {previous, resulting} or batch.current_quantity <= 0:
            raise Conflict("invalid_batch_transition", "The batch cannot make this transition")
        now = orders.clock(db)
        if (
            operation == "release"
            and batch.expiry_date is not None
            and batch.expiry_date < local_date(now, store.timezone)
        ):
            raise Conflict("invalid_batch_transition", "Expired stock cannot be released")
        event = None
        if batch.status != resulting:
            event = change_status(
                db, batch, resulting, body.reason, body.notes, access.user_id, now
            )
            db.flush()
        recorded = InventoryBatchLifecycleRequest(
            organization_id=org_id,
            store_id=store_id,
            batch_id=batch.id,
            performed_by=access.user_id,
            operation=operation,
            idempotency_key=key,
            request_fingerprint=request_hash,
            fingerprint_version=version,
            resulting_status=resulting,
            event_previous_status=previous,
            status_event_id=event.id if event else None,
        )
        db.add(recorded)
        db.flush()
        return lifecycle_result(db, recorded)


def status_history(
    db: Session,
    user_id: UUID,
    org_id: UUID,
    store_id: UUID,
    batch_id: UUID,
    query: StatusHistoryQuery,
) -> Page[StatusEventResponse]:
    _, visible = read_scope(db, user_id, org_id, store_id, query.include_inactive_store)
    found(repo.batch_detail(db, org_id, store_id, batch_id, visible))
    events, total = repo.status_events(db, org_id, store_id, batch_id, visible, query)
    return Page(
        items=[StatusEventResponse.model_validate(event) for event in events],
        total=total,
        limit=query.limit,
        offset=query.offset,
    )


def summary(
    db: Session, user_id: UUID, org_id: UUID, store_id: UUID, query: SummaryQuery
) -> InventoryReport[SummaryListing]:
    store, visible = read_scope(db, user_id, org_id, store_id, False)
    now = orders.clock(db)
    today = local_date(now, store.timezone)
    items, total = inventory_reports.summary(db, org_id, store_id, visible, today, query)
    return InventoryReport[SummaryListing](
        items=items,
        total=total,
        limit=query.limit,
        offset=query.offset,
        reference_at=now,
        local_date=today,
        window_days=query.window_days,
    )


def expiring(
    db: Session, user_id: UUID, org_id: UUID, store_id: UUID, query: ExpiringQuery
) -> InventoryReport[ExpiringBatch]:
    store, visible = read_scope(db, user_id, org_id, store_id, False)
    now = orders.clock(db)
    today = local_date(now, store.timezone)
    items, total = inventory_reports.expiring(db, org_id, store_id, visible, today, query)
    return InventoryReport[ExpiringBatch](
        items=items,
        total=total,
        limit=query.limit,
        offset=query.offset,
        reference_at=now,
        local_date=today,
        window_days=query.window_days,
    )


def reconciliation(
    db: Session, user_id: UUID, org_id: UUID, store_id: UUID, query: ReconciliationQuery
) -> ReconciliationResponse:
    access = scope(db, user_id, org_id, store_id)
    access.visible_store(organizations.store(db, org_id, store_id))
    access.require_store("store.inventory.adjust")
    visible = store_visibility(org_id, store_id, user_id, "store.inventory.adjust")
    return inventory_reports.reconciliation(db, org_id, store_id, visible, query)
