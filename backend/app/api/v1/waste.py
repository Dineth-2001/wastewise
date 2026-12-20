from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response

from app.api.catalogue import CatalogueRoute, ErrorResponse, unique_query
from app.api.v1.auth import DB, Bearer, Config, Current
from app.api.v1.inventory import ReceivingRoute, receipt_key
from app.schemas.catalogue import Page
from app.schemas.waste import WasteCreate, WasteDetailQuery, WasteQuery, WasteResponse
from app.services import waste


class WasteWriteRoute(ReceivingRoute):
    body_limit = 16 * 1024
    too_large_code = "waste_request_too_large"
    too_large_message = "Waste request exceeds 16 KiB"


PREFIX = "/organizations/{org_id}/stores/{store_id}/waste-records"
router = APIRouter(
    prefix=PREFIX,
    tags=["waste"],
    route_class=CatalogueRoute,
    dependencies=[Depends(unique_query)],
    responses={422: {"model": ErrorResponse}},
)
writes = APIRouter(
    prefix=PREFIX,
    tags=["waste"],
    route_class=WasteWriteRoute,
    dependencies=[Depends(unique_query)],
    responses={422: {"model": ErrorResponse}},
)


@writes.post(
    "", status_code=201, responses={200: {"model": WasteResponse}, 413: {"model": ErrorResponse}}
)
def record_waste(
    org_id: UUID,
    store_id: UUID,
    body: WasteCreate,
    db: DB,
    cfg: Config,
    token: Bearer,
    request: Request,
    result: Response,
    key: Annotated[str, Depends(receipt_key)],
) -> WasteResponse:
    record, replay = waste.record(db, cfg, token, org_id, store_id, key, body)
    result.headers["Location"] = request.url_for(
        "get_waste",
        org_id=org_id,
        store_id=store_id,
        waste_record_id=record.id,
    ).path
    if replay:
        result.status_code = 200
    return record


@router.get("")
def list_waste(
    org_id: UUID, store_id: UUID, db: DB, user: Current, query: Annotated[WasteQuery, Query()]
) -> Page[WasteResponse]:
    return waste.list_waste(db, user.id, org_id, store_id, query)


@router.get("/{waste_record_id}")
def get_waste(
    org_id: UUID,
    store_id: UUID,
    waste_record_id: UUID,
    db: DB,
    user: Current,
    query: Annotated[WasteDetailQuery, Query()],
) -> WasteResponse:
    visible = waste.read_visibility(db, user.id, org_id, store_id, query.include_inactive_store)
    return waste.detail(db, org_id, store_id, waste_record_id, visible)
