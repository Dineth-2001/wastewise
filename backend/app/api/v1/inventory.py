from collections.abc import Callable, Coroutine
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query, Request, Response
from starlette.requests import ClientDisconnect
from starlette.types import Message

from app.api.auth_errors import safe_response
from app.api.catalogue import CatalogueRoute, ErrorResponse, unique_query
from app.api.v1.auth import DB, Bearer, Config, Current
from app.schemas.catalogue import Page
from app.schemas.inventory import (
    BODY_LIMIT,
    KEY_PATTERN,
    AdjustmentAccepted,
    AdjustmentCreate,
    BatchesQuery,
    BatchResponse,
    ExpiringBatch,
    ExpiringQuery,
    InventoryDetailQuery,
    InventoryReceiptResponse,
    InventoryReport,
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
from app.services import inventory
from app.services.catalogue_access import CatalogueError


class ReceivingRoute(CatalogueRoute):
    body_limit = BODY_LIMIT
    too_large_code = "receipt_too_large"
    too_large_message = "Receipt request exceeds 256 KiB"

    def get_route_handler(self) -> Callable[[Request], Coroutine[Any, Any, Response]]:
        route = super().get_route_handler()

        async def bounded_body(request: Request) -> Response:
            data = bytearray()
            try:
                async for chunk in request.stream():
                    if len(data) + len(chunk) > self.body_limit:
                        return safe_response(413, self.too_large_code, self.too_large_message)
                    data.extend(chunk)
            except ClientDisconnect:
                return safe_response(422, "invalid_request", "Incomplete inventory request")

            delivered = False

            async def receive_body() -> Message:
                nonlocal delivered
                if delivered:
                    return await request.receive()
                delivered = True
                return {"type": "http.request", "body": bytes(data), "more_body": False}

            return await route(Request(request.scope, receive_body))

        return bounded_body


class InventoryMutationRoute(ReceivingRoute):
    body_limit = 16 * 1024
    too_large_code = "inventory_request_too_large"
    too_large_message = "Inventory request exceeds 16 KiB"


def receipt_key(
    request: Request,
    value: Annotated[str, Header(alias="Idempotency-Key", pattern=KEY_PATTERN)],
) -> str:
    if len(request.headers.getlist("idempotency-key")) != 1:
        raise CatalogueError(422, "invalid_request", "Supply exactly one idempotency key")
    return value


PREFIX = "/organizations/{org_id}/stores/{store_id}"
router = APIRouter(
    prefix=f"{PREFIX}/inventory",
    route_class=CatalogueRoute,
    tags=["inventory"],
    dependencies=[Depends(unique_query)],
    responses={422: {"model": ErrorResponse}},
)
receiving = APIRouter(
    prefix=PREFIX,
    route_class=ReceivingRoute,
    tags=["inventory"],
    dependencies=[Depends(unique_query)],
    responses={422: {"model": ErrorResponse}},
)


@receiving.post(
    "/purchase-orders/{order_id}/receive",
    status_code=201,
    responses={200: {"model": ReceiptAccepted}, 413: {"model": ErrorResponse}},
)
def receive_order(
    org_id: UUID,
    store_id: UUID,
    order_id: UUID,
    body: ReceiptCreate,
    db: DB,
    cfg: Config,
    token: Bearer,
    request: Request,
    result: Response,
    key: Annotated[str, Depends(receipt_key)],
) -> ReceiptAccepted:
    receipt, replay = inventory.receive(db, cfg, token, org_id, store_id, order_id, key, body)
    result.headers["Location"] = request.url_for(
        "get_inventory_receipt",
        org_id=org_id,
        store_id=store_id,
        receipt_id=receipt.id,
    ).path
    if replay:
        result.status_code = 200
    return receipt


@router.get("/receipts")
def list_inventory_receipts(
    org_id: UUID,
    store_id: UUID,
    db: DB,
    user: Current,
    query: Annotated[ReceiptsQuery, Query()],
) -> Page[InventoryReceiptResponse]:
    return inventory.list_receipts(db, user.id, org_id, store_id, query)


@router.get("/receipts/{receipt_id}")
def get_inventory_receipt(
    org_id: UUID,
    store_id: UUID,
    receipt_id: UUID,
    db: DB,
    user: Current,
    query: Annotated[ReceiptDetailQuery, Query()],
) -> ReceiptDetail:
    return inventory.get_receipt(db, user.id, org_id, store_id, receipt_id, query)


@router.get("/batches")
def list_inventory_batches(
    org_id: UUID,
    store_id: UUID,
    db: DB,
    user: Current,
    query: Annotated[BatchesQuery, Query()],
) -> Page[BatchResponse]:
    return inventory.list_batches(db, user.id, org_id, store_id, query)


@router.get("/batches/{batch_id}")
def get_inventory_batch(
    org_id: UUID,
    store_id: UUID,
    batch_id: UUID,
    db: DB,
    user: Current,
    query: Annotated[InventoryDetailQuery, Query()],
) -> BatchResponse:
    return inventory.get_batch(
        db, user.id, org_id, store_id, batch_id, query.include_inactive_store
    )


@router.get("/movements")
def list_inventory_movements(
    org_id: UUID,
    store_id: UUID,
    db: DB,
    user: Current,
    query: Annotated[MovementsQuery, Query()],
) -> Page[MovementHistoryResponse]:
    return inventory.list_movements(db, user.id, org_id, store_id, query)


mutations = APIRouter(
    prefix=f"{PREFIX}/inventory",
    route_class=InventoryMutationRoute,
    tags=["inventory"],
    dependencies=[Depends(unique_query)],
    responses={422: {"model": ErrorResponse}, 413: {"model": ErrorResponse}},
)

Key = Annotated[str, Depends(receipt_key)]


@receiving.post(
    "/inventory/opening-stock",
    status_code=201,
    responses={200: {"model": OpeningStockAccepted}, 413: {"model": ErrorResponse}},
)
def opening_stock(
    org_id: UUID,
    store_id: UUID,
    body: OpeningStockCreate,
    db: DB,
    cfg: Config,
    token: Bearer,
    request: Request,
    result: Response,
    key: Key,
) -> OpeningStockAccepted:
    receipt, replay = inventory.opening_stock(db, cfg, token, org_id, store_id, key, body)
    result.headers["Location"] = request.url_for(
        "get_inventory_receipt",
        org_id=org_id,
        store_id=store_id,
        receipt_id=receipt.id,
    ).path
    if replay:
        result.status_code = 200
    return receipt


@mutations.post(
    "/batches/{batch_id}/adjustments",
    status_code=201,
    responses={200: {"model": AdjustmentAccepted}},
)
def adjust_batch(
    org_id: UUID,
    store_id: UUID,
    batch_id: UUID,
    body: AdjustmentCreate,
    db: DB,
    cfg: Config,
    token: Bearer,
    result: Response,
    key: Key,
) -> AdjustmentAccepted:
    adjustment, replay = inventory.adjust(db, cfg, token, org_id, store_id, batch_id, key, body)
    if replay:
        result.status_code = 200
    return adjustment


@mutations.post("/batches/{batch_id}/quarantine")
def quarantine_batch(
    org_id: UUID,
    store_id: UUID,
    batch_id: UUID,
    body: QuarantineCreate,
    db: DB,
    cfg: Config,
    token: Bearer,
    key: Key,
) -> LifecycleResponse:
    return inventory.lifecycle(db, cfg, token, org_id, store_id, batch_id, "quarantine", key, body)


@mutations.post("/batches/{batch_id}/release")
def release_batch(
    org_id: UUID,
    store_id: UUID,
    batch_id: UUID,
    body: ReleaseCreate,
    db: DB,
    cfg: Config,
    token: Bearer,
    key: Key,
) -> LifecycleResponse:
    return inventory.lifecycle(db, cfg, token, org_id, store_id, batch_id, "release", key, body)


@router.get("/batches/{batch_id}/status-history")
def batch_status_history(
    org_id: UUID,
    store_id: UUID,
    batch_id: UUID,
    db: DB,
    user: Current,
    query: Annotated[StatusHistoryQuery, Query()],
) -> Page[StatusEventResponse]:
    return inventory.status_history(db, user.id, org_id, store_id, batch_id, query)


@router.get("/summary")
def inventory_summary(
    org_id: UUID, store_id: UUID, db: DB, user: Current, query: Annotated[SummaryQuery, Query()]
) -> InventoryReport[SummaryListing]:
    return inventory.summary(db, user.id, org_id, store_id, query)


@router.get("/expiring")
def expiring_stock(
    org_id: UUID, store_id: UUID, db: DB, user: Current, query: Annotated[ExpiringQuery, Query()]
) -> InventoryReport[ExpiringBatch]:
    return inventory.expiring(db, user.id, org_id, store_id, query)


@router.get("/reconciliation")
def reconcile_inventory(
    org_id: UUID,
    store_id: UUID,
    db: DB,
    user: Current,
    query: Annotated[ReconciliationQuery, Query()],
) -> ReconciliationResponse:
    return inventory.reconciliation(db, user.id, org_id, store_id, query)
