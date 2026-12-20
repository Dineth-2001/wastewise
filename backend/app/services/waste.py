from decimal import ROUND_HALF_UP, Decimal, localcontext
from uuid import UUID, uuid4

from sqlalchemy import ColumnElement, true
from sqlalchemy.orm import Session

from app.core.security import AuthSettings
from app.models import InventoryMovement, WasteRecord
from app.repositories import inventory as inventory_repo
from app.repositories import organizations, procurement
from app.repositories import waste as repo
from app.schemas.catalogue import Page
from app.schemas.waste import WasteCreate, WasteQuery, WasteResponse
from app.services.auth import authenticated
from app.services.catalogue_access import CatalogueError, Conflict, mutation, scope
from app.services.inventory import (
    change_status,
    local_date,
    lock_inventory_batch,
    operation_fingerprint,
    operational_product,
    same_fingerprint,
)
from app.services.procurement import found, response, store_visibility, whole_unit

FINGERPRINT_VERSION = 1


def fingerprint(body: WasteCreate, version: int = FINGERPRINT_VERSION) -> bytes:
    return operation_fingerprint(
        version,
        "waste.record",
        str(body.batch_id),
        format(body.quantity, ".3f"),
        body.reason,
        body.notes,
    )


def waste_cost(quantity: Decimal, unit_cost: Decimal) -> Decimal:
    with localcontext() as context:
        context.prec = 40
        return (quantity * unit_cost).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)


def historical_response(record: WasteRecord, movement_id: UUID | None) -> WasteResponse:
    if movement_id is None:
        raise RuntimeError("Waste movement invariant violated")
    return response(
        WasteResponse,
        record,
        movement_id=movement_id,
        waste_cost=waste_cost(record.quantity, record.unit_acquisition_cost),
    )


def detail(
    db: Session,
    org_id: UUID,
    store_id: UUID,
    waste_id: UUID,
    visible: ColumnElement[bool],
) -> WasteResponse:
    return historical_response(*found(repo.detail(db, org_id, store_id, waste_id, visible)))


def record(
    db: Session,
    cfg: AuthSettings,
    token: str,
    org_id: UUID,
    store_id: UUID,
    key: str,
    body: WasteCreate,
) -> tuple[WasteResponse, bool]:
    with mutation(db, cfg, token, org_id, store_id, organization_lock="shared") as access:
        store = access.visible_store(organizations.store(db, org_id, store_id))
        access.require_store("store.waste.record")
        # The coordination helper only resolves scope and locks. Eligibility follows replay.
        batch = lock_inventory_batch(db, org_id, store_id, body.batch_id)
        authenticated(db, cfg, token)
        existing = repo.existing(db, org_id, store_id, access.user_id, key)
        if existing is not None:
            same_fingerprint(
                existing.request_fingerprint, fingerprint(body, existing.fingerprint_version)
            )
            return detail(db, org_id, store_id, existing.id, true()), True

        products = inventory_repo.listing_products(db, org_id, store_id, {batch.store_product_id})
        product = operational_product(products, batch.store_product_id)
        if batch.status == "closed":
            raise Conflict("batch_closed", "Closed batches cannot be deducted")
        if not whole_unit(product.unit_of_measure, body.quantity):
            raise CatalogueError(
                422, "invalid_waste_quantity", "Count-based batches require whole quantities"
            )
        remaining = batch.current_quantity - body.quantity
        if remaining < 0:
            raise Conflict("insufficient_physical_stock", "The deduction exceeds physical stock")
        now = procurement.clock(db)
        if body.reason == "expired" and (
            batch.expiry_date is None or batch.expiry_date >= local_date(now, store.timezone)
        ):
            raise Conflict(
                "invalid_waste_expiry_reason", "The batch is not expired at the waste event"
            )
        currency = inventory_repo.acquisition_currencies(db, org_id, store_id, {batch.id}).get(
            batch.id
        )
        if currency is None:
            raise RuntimeError("Waste acquisition receipt invariant violated")
        waste = WasteRecord(
            id=uuid4(),
            organization_id=org_id,
            store_id=store_id,
            batch_id=batch.id,
            store_product_id=batch.store_product_id,
            recorded_by=access.user_id,
            quantity=body.quantity,
            reason=body.reason,
            notes=body.notes,
            wasted_at=now,
            unit_acquisition_cost=batch.unit_cost,
            acquisition_currency_code=currency,
            acquisition_cost_origin=batch.acquisition_cost_origin,
            idempotency_key=key,
            request_fingerprint=fingerprint(body),
            fingerprint_version=FINGERPRINT_VERSION,
        )
        db.add(waste)
        db.flush()
        batch.current_quantity = remaining
        batch.updated_at = now
        if remaining == 0:
            change_status(db, batch, "closed", "zero_balance", None, access.user_id, now)
        movement = InventoryMovement(
            id=uuid4(),
            organization_id=org_id,
            store_id=store_id,
            batch_id=batch.id,
            waste_record_id=waste.id,
            movement_type="WASTE",
            quantity_delta=-waste.quantity,
            performed_by=access.user_id,
            occurred_at=now,
        )
        db.add(movement)
        db.flush()
        return historical_response(waste, movement.id), False


def read_visibility(
    db: Session,
    user_id: UUID,
    org_id: UUID,
    store_id: UUID,
    history: bool,
) -> ColumnElement[bool]:
    access = scope(db, user_id, org_id, store_id)
    if history:
        access.require_org("org.manage")
    store = access.visible_store(organizations.store(db, org_id, store_id), inspect=history)
    access.require_store("store.waste.read")
    if store.is_active:
        return store_visibility(org_id, store_id, user_id, "store.waste.read")
    return organizations.active_org_grant(org_id, user_id, {"organization_admin"})


def list_waste(
    db: Session, user_id: UUID, org_id: UUID, store_id: UUID, query: WasteQuery
) -> Page[WasteResponse]:
    visible = read_visibility(db, user_id, org_id, store_id, query.include_inactive_store)
    rows, total = repo.waste_page(db, org_id, store_id, visible, query)
    return Page(
        items=[historical_response(row, movement_id) for row, movement_id in rows],
        total=total,
        limit=query.limit,
        offset=query.offset,
    )
