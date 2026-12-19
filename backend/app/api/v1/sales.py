from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response

from app.api.catalogue import CatalogueRoute, ErrorResponse, unique_query
from app.api.v1.auth import DB, Bearer, Config, Current
from app.api.v1.inventory import ReceivingRoute, receipt_key
from app.schemas.catalogue import Page
from app.schemas.sales import SaleCreate, SaleDetail, SaleDetailQuery, SaleQuery, SaleSummary
from app.services import sales


class SalesWriteRoute(ReceivingRoute):
    body_limit = 64 * 1024
    too_large_code = "sale_request_too_large"
    too_large_message = "Sale request exceeds 64 KiB"


prefix = "/organizations/{org_id}/stores/{store_id}/sales"
router = APIRouter(
    prefix=prefix,
    tags=["sales"],
    route_class=CatalogueRoute,
    dependencies=[Depends(unique_query)],
    responses={422: {"model": ErrorResponse}},
)
writes = APIRouter(
    prefix=prefix,
    tags=["sales"],
    route_class=SalesWriteRoute,
    dependencies=[Depends(unique_query)],
    responses={422: {"model": ErrorResponse}},
)


@writes.post(
    "", status_code=201, responses={200: {"model": SaleDetail}, 413: {"model": ErrorResponse}}
)
def record_sale(
    org_id: UUID,
    store_id: UUID,
    body: SaleCreate,
    db: DB,
    cfg: Config,
    token: Bearer,
    request: Request,
    result: Response,
    key: Annotated[str, Depends(receipt_key)],
) -> SaleDetail:
    sale, replay = sales.record(db, cfg, token, org_id, store_id, key, body)
    result.headers["Location"] = request.url_for(
        "get_sale",
        org_id=org_id,
        store_id=store_id,
        sale_id=sale.id,
    ).path
    if replay:
        result.status_code = 200
    return sale


@router.get("")
def list_sales(
    org_id: UUID, store_id: UUID, db: DB, user: Current, query: Annotated[SaleQuery, Query()]
) -> Page[SaleSummary]:
    return sales.list_sales(db, user.id, org_id, store_id, query)


@router.get("/{sale_id}")
def get_sale(
    org_id: UUID,
    store_id: UUID,
    sale_id: UUID,
    db: DB,
    user: Current,
    query: Annotated[SaleDetailQuery, Query()],
) -> SaleDetail:
    visible = sales.read_visibility(db, user.id, org_id, store_id, query.include_inactive_store)
    return sales.detail_response(db, org_id, store_id, sale_id, visible)
