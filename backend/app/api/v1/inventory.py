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
    BatchesQuery,
    BatchResponse,
    InventoryDetailQuery,
    MovementResponse,
    MovementsQuery,
    ReceiptAccepted,
    ReceiptCreate,
    ReceiptDetail,
    ReceiptDetailQuery,
    ReceiptResponse,
    ReceiptsQuery,
)
from app.services import inventory
from app.services.catalogue_access import CatalogueError


class ReceivingRoute(CatalogueRoute):
    def get_route_handler(self) -> Callable[[Request], Coroutine[Any, Any, Response]]:
        route = super().get_route_handler()

        async def bounded_body(request: Request) -> Response:
            data = bytearray()
            try:
                async for chunk in request.stream():
                    if len(data) + len(chunk) > BODY_LIMIT:
                        return safe_response(
                            413, "receipt_too_large", "Receipt request exceeds 256 KiB"
                        )
                    data.extend(chunk)
            except ClientDisconnect:
                return safe_response(422, "invalid_request", "Incomplete receipt request")

            delivered = False

            async def receive_body() -> Message:
                nonlocal delivered
                if delivered:
                    return await request.receive()
                delivered = True
                return {"type": "http.request", "body": bytes(data), "more_body": False}

            return await route(Request(request.scope, receive_body))

        return bounded_body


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
) -> Page[ReceiptResponse]:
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
) -> Page[MovementResponse]:
    return inventory.list_movements(db, user.id, org_id, store_id, query)
