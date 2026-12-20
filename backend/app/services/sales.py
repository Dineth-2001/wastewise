from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal, localcontext
from uuid import UUID, uuid4

from sqlalchemy import ColumnElement, true
from sqlalchemy.orm import Session

from app.core.security import AuthSettings
from app.models import InventoryBatch, InventoryMovement, Sale, SaleAllocation, SaleItem, Store
from app.repositories import inventory as inventory_repo
from app.repositories import organizations, procurement
from app.repositories import sales as repo
from app.schemas.catalogue import Page
from app.schemas.sales import (
    MAX_ALLOCATIONS,
    AllocationResponse,
    CurrencyCost,
    SaleCreate,
    SaleDetail,
    SaleItemCreate,
    SaleItemResponse,
    SaleQuery,
    SaleSummary,
)
from app.services.auth import authenticated
from app.services.catalogue_access import CatalogueError, Conflict, mutation, scope
from app.services.inventory import (
    change_status,
    local_date,
    lock_inventory_listings,
    operation_fingerprint,
    operational_product,
    same_fingerprint,
)
from app.services.procurement import found, response, store_visibility, whole_unit

FINGERPRINT_VERSION = 1
MONEY_SCALE = Decimal("0.0001")


@dataclass(frozen=True)
class Allocation:
    batch_id: UUID
    quantity: Decimal


class BusinessDateChanged(Exception):
    pass


def fingerprint(body: SaleCreate, version: int = FINGERPRINT_VERSION) -> bytes:
    items = [
        (
            str(item.store_product_id),
            format(item.quantity, ".3f"),
            format(item.expected_list_price, ".4f"),
            format(item.actual_price, ".4f"),
        )
        for item in sorted(body.items, key=lambda item: item.store_product_id)
    ]
    return operation_fingerprint(version, "sales.record", body.external_reference, items)


def plan_and_lock(
    db: Session,
    cfg: AuthSettings,
    token: str,
    org_id: UUID,
    store: Store,
    items: list[SaleItemCreate],
) -> tuple[datetime, dict[UUID, list[Allocation]], dict[UUID, InventoryBatch]]:
    # This savepoint starts after listing locks. A date change rolls back only
    # candidate-row locks and discards the quantities read for that local date.
    for _ in range(2):
        try:
            with db.begin_nested():
                today = local_date(procurement.clock(db), store.timezone)
                plan: dict[UUID, list[Allocation]] = {}
                budget = MAX_ALLOCATIONS
                for item in items:
                    rows = repo.candidates(
                        db, org_id, store.id, item.store_product_id, today, budget + 1
                    )
                    remaining = item.quantity
                    allocations = []
                    for batch_id, current in rows:
                        if budget == 0:
                            # A bounded prefix can hide a shortage behind fragmentation.
                            # Inspect the full balance only when the allocation limit is reached.
                            if (
                                repo.sellable_quantity(
                                    db, org_id, store.id, item.store_product_id, today
                                )
                                < item.quantity
                            ):
                                break
                            raise Conflict(
                                "sale_allocation_limit", "Sale exceeds the allocation limit"
                            )
                        quantity = min(remaining, current)
                        allocations.append(Allocation(batch_id, quantity))
                        budget -= 1
                        remaining -= quantity
                        if remaining == 0:
                            break
                    if remaining != 0:
                        raise Conflict(
                            "insufficient_sellable_stock",
                            "The sale cannot be fulfilled from sellable stock",
                        )
                    plan[item.store_product_id] = allocations
                ids = {
                    allocation.batch_id
                    for allocations in plan.values()
                    for allocation in allocations
                }
                batches = inventory_repo.lock_batches(db, org_id, store.id, ids)
                now = procurement.clock(db)
                authenticated(db, cfg, token)
                if local_date(now, store.timezone) != today:
                    raise BusinessDateChanged
                for listing_id, allocations in plan.items():
                    for allocation in allocations:
                        batch = batches.get(allocation.batch_id)
                        if (
                            batch is None
                            or batch.store_product_id != listing_id
                            or batch.status != "available"
                            or batch.current_quantity < allocation.quantity
                            or (batch.expiry_date is not None and batch.expiry_date < today)
                        ):
                            raise Conflict(
                                "invalid_inventory_state",
                                "A selected batch is no longer eligible",
                            )
                return now, plan, batches
        except BusinessDateChanged:
            # Read-only ORM state fetched inside a savepoint is not necessarily
            # expired automatically by SQLAlchemy when the savepoint rolls back.
            db.expire_all()
    raise Conflict(
        "inventory_business_date_changed", "The store business date changed; retry the sale"
    )


def financial_summary(
    sale: Sale, count: int, list_value: Decimal, revenue: Decimal, costs: dict[str, Decimal]
) -> SaleSummary:
    with localcontext() as context:
        # Request limits bound raw aggregates well below this precision, including
        # the intermediate division used by margins.
        context.prec = 80
        context.rounding = ROUND_HALF_UP
        compatible = costs.keys() == {sale.currency_code}
        profit = revenue - costs[sale.currency_code] if compatible else None
        margin = profit * 100 / revenue if profit is not None and revenue else None
        return response(
            SaleSummary,
            sale,
            item_count=count,
            revenue=revenue.quantize(MONEY_SCALE),
            list_price_value=list_value.quantize(MONEY_SCALE),
            discount_amount=(list_value - revenue).quantize(MONEY_SCALE),
            cogs_by_currency=[
                CurrencyCost(currency_code=currency, amount=amount.quantize(MONEY_SCALE))
                for currency, amount in sorted(costs.items())
            ],
            cost_currency_status="compatible" if compatible else "incompatible",
            gross_profit=profit.quantize(MONEY_SCALE) if profit is not None else None,
            gross_profit_margin_percent=margin.quantize(MONEY_SCALE)
            if margin is not None
            else None,
        )


def detail_response(
    db: Session,
    org_id: UUID,
    store_id: UUID,
    sale_id: UUID,
    visible: ColumnElement[bool],
) -> SaleDetail:
    rows = repo.detail(db, org_id, store_id, sale_id, visible)
    found(rows[0] if rows else None)
    sale = rows[0][0]
    items: dict[UUID, SaleItemResponse] = {}
    costs: dict[str, Decimal] = defaultdict(Decimal)
    with localcontext() as context:
        context.prec = 80
        list_value = revenue = Decimal(0)
        for _, item, allocation in rows:
            if item.id not in items:
                items[item.id] = response(SaleItemResponse, item, allocations=[])
                list_value += item.quantity * item.unit_list_price
                revenue += item.quantity * item.unit_selling_price
            items[item.id].allocations.append(AllocationResponse.model_validate(allocation))
            costs[allocation.acquisition_currency_code] += (
                allocation.quantity * allocation.unit_acquisition_cost
            )
    totals = financial_summary(sale, len(items), list_value, revenue, costs)
    return response(SaleDetail, totals, items=list(items.values()))


def record(
    db: Session,
    cfg: AuthSettings,
    token: str,
    org_id: UUID,
    store_id: UUID,
    key: str,
    body: SaleCreate,
) -> tuple[SaleDetail, bool]:
    with mutation(db, cfg, token, org_id, store_id, organization_lock="shared") as access:
        store = access.visible_store(organizations.store(db, org_id, store_id))
        access.require_store("store.sales.record")
        existing = repo.replay_id(db, org_id, store_id, access.user_id, key)
        if existing is not None:
            same_fingerprint(
                existing.request_fingerprint, fingerprint(body, existing.fingerprint_version)
            )
            result = detail_response(db, org_id, store_id, existing.id, true())
            if any(item.unit_selling_price < item.unit_list_price for item in result.items):
                access.require_store("store.catalog.write")
            return result, True

        items = sorted(body.items, key=lambda item: item.store_product_id)
        ids = {item.store_product_id for item in items}
        listings = lock_inventory_listings(db, org_id, store_id, ids)
        authenticated(db, cfg, token)
        products = inventory_repo.listing_products(db, org_id, store_id, ids)
        for item in items:
            product = operational_product(products, item.store_product_id)
            if not whole_unit(product.unit_of_measure, item.quantity):
                raise CatalogueError(
                    422, "invalid_sale_quantity", "Count-based listings require whole quantities"
                )
            price = listings[item.store_product_id].selling_price
            if item.expected_list_price != price:
                raise Conflict("stale_list_price", "The listing price has changed")
            if item.actual_price > price:
                raise CatalogueError(
                    422, "invalid_selling_price", "Selling price cannot exceed list price"
                )
            if item.actual_price < price:
                access.require_store("store.catalog.write")

        sold_at, plan, batches = plan_and_lock(db, cfg, token, org_id, store, items)
        currencies = inventory_repo.acquisition_currencies(db, org_id, store_id, set(batches))
        if currencies.keys() != batches.keys():
            raise Conflict("invalid_inventory_state", "A selected batch has no historical receipt")

        sale_id = uuid4()
        sale = Sale(
            id=sale_id,
            organization_id=org_id,
            store_id=store_id,
            recorded_by=access.user_id,
            transaction_number=f"SAL-{sale_id.hex.upper()}",
            sold_at=sold_at,
            currency_code=access.organization.currency_code,
            external_reference=body.external_reference,
            idempotency_key=key,
            request_fingerprint=fingerprint(body),
            fingerprint_version=FINGERPRINT_VERSION,
        )
        db.add(sale)
        db.flush()
        lines = [
            SaleItem(
                id=uuid4(),
                organization_id=org_id,
                store_id=store_id,
                sale_id=sale.id,
                store_product_id=item.store_product_id,
                quantity=item.quantity,
                unit_list_price=listings[item.store_product_id].selling_price,
                unit_selling_price=item.actual_price,
            )
            for item in items
        ]
        db.add_all(lines)
        db.flush()
        allocations = []
        for line in lines:
            for sequence, entry in enumerate(plan[line.store_product_id], 1):
                batch = batches[entry.batch_id]
                allocations.append(
                    SaleAllocation(
                        id=uuid4(),
                        organization_id=org_id,
                        store_id=store_id,
                        sale_item_id=line.id,
                        store_product_id=line.store_product_id,
                        batch_id=batch.id,
                        allocation_sequence=sequence,
                        quantity=entry.quantity,
                        unit_acquisition_cost=batch.unit_cost,
                        acquisition_currency_code=currencies[batch.id],
                        acquisition_cost_origin=batch.acquisition_cost_origin,
                    )
                )
        db.add_all(allocations)
        db.flush()
        closing = {
            entry.batch_id
            for entry in allocations
            if batches[entry.batch_id].current_quantity == entry.quantity
        }
        sequences = inventory_repo.status_sequences(db, org_id, store_id, closing)
        for allocation in allocations:
            batch = batches[allocation.batch_id]
            batch.current_quantity -= allocation.quantity
            batch.updated_at = sold_at
            if batch.current_quantity == 0:
                change_status(
                    db,
                    batch,
                    "closed",
                    "zero_balance",
                    None,
                    access.user_id,
                    sold_at,
                    sequence=sequences.get(batch.id, 1),
                )
            db.add(
                InventoryMovement(
                    organization_id=org_id,
                    store_id=store_id,
                    batch_id=batch.id,
                    movement_type="SALE",
                    quantity_delta=-allocation.quantity,
                    sale_allocation_id=allocation.id,
                    performed_by=access.user_id,
                    occurred_at=sold_at,
                )
            )
        db.flush()
        return detail_response(db, org_id, store_id, sale.id, true()), False


def read_visibility(
    db: Session, user_id: UUID, org_id: UUID, store_id: UUID, history: bool
) -> ColumnElement[bool]:
    access = scope(db, user_id, org_id, store_id)
    if history:
        access.require_org("org.manage")
    store = access.visible_store(organizations.store(db, org_id, store_id), inspect=history)
    access.require_store("store.sales.read")
    if store.is_active:
        return store_visibility(org_id, store_id, user_id, "store.sales.read")
    return organizations.active_org_grant(org_id, user_id, {"organization_admin"})


def list_sales(
    db: Session, user_id: UUID, org_id: UUID, store_id: UUID, query: SaleQuery
) -> Page[SaleSummary]:
    visible = read_visibility(db, user_id, org_id, store_id, query.include_inactive_store)
    rows, total = repo.sale_page(db, org_id, store_id, visible, query)
    sales: dict[UUID, tuple[Sale, int, Decimal, Decimal, dict[str, Decimal]]] = {}
    for sale, count, list_value, revenue, currency, cost in rows:
        values = sales.setdefault(sale.id, (sale, count, list_value, revenue, {}))
        values[-1][currency] = cost
    return Page(
        items=[financial_summary(*values) for values in sales.values()],
        total=total,
        limit=query.limit,
        offset=query.offset,
    )
