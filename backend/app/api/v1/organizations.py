from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response

from app.api.catalogue import CatalogueRoute, ErrorResponse, unique_query
from app.api.v1.auth import DB, Bearer, Config, Current
from app.schemas.catalogue import (
    DetailQuery,
    OrganizationPatch,
    OrganizationResponse,
    OrganizationsQuery,
    Page,
    StoreCreate,
    StorePatch,
    StoreResponse,
    StoresQuery,
)
from app.services import organizations

router = APIRouter(
    prefix="/organizations",
    route_class=CatalogueRoute,
    dependencies=[Depends(unique_query)],
    responses={422: {"model": ErrorResponse}},
)


@router.get("", tags=["organizations"])
def list_organizations(
    db: DB, user: Current, query: Annotated[OrganizationsQuery, Query()]
) -> Page[OrganizationResponse]:
    return organizations.list_organizations(db, user.id, query)


@router.get("/{org_id}", tags=["organizations"])
def get_organization(org_id: UUID, db: DB, user: Current) -> OrganizationResponse:
    return organizations.get_organization(db, user.id, org_id)


@router.patch("/{org_id}", tags=["organizations"])
def update_organization(
    org_id: UUID, body: OrganizationPatch, db: DB, cfg: Config, token: Bearer
) -> OrganizationResponse:
    return organizations.update_organization(db, cfg, token, org_id, body)


@router.get("/{org_id}/stores", tags=["stores"])
def list_stores(
    org_id: UUID, db: DB, user: Current, query: Annotated[StoresQuery, Query()]
) -> Page[StoreResponse]:
    return organizations.list_stores(db, user.id, org_id, query)


@router.post("/{org_id}/stores", tags=["stores"], status_code=201)
def create_store(
    org_id: UUID,
    body: StoreCreate,
    db: DB,
    cfg: Config,
    token: Bearer,
    request: Request,
    response: Response,
) -> StoreResponse:
    result = organizations.create_store(db, cfg, token, org_id, body)
    response.headers["Location"] = request.url_for(
        "get_store", org_id=org_id, store_id=result.id
    ).path
    return result


@router.get("/{org_id}/stores/{store_id}", tags=["stores"])
def get_store(
    org_id: UUID, store_id: UUID, db: DB, user: Current, query: Annotated[DetailQuery, Query()]
) -> StoreResponse:
    return organizations.get_store(
        db, user.id, org_id, store_id, include_inactive=query.include_inactive
    )


@router.patch("/{org_id}/stores/{store_id}", tags=["stores"])
def update_store(
    org_id: UUID, store_id: UUID, body: StorePatch, db: DB, cfg: Config, token: Bearer
) -> StoreResponse:
    return organizations.update_store(db, cfg, token, org_id, store_id, body)


@router.post("/{org_id}/stores/{store_id}/deactivate", tags=["stores"], status_code=204)
def deactivate_store(org_id: UUID, store_id: UUID, db: DB, cfg: Config, token: Bearer) -> None:
    organizations.deactivate_store(db, cfg, token, org_id, store_id)
