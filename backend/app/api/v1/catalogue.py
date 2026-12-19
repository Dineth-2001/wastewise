from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response

from app.api.catalogue import CatalogueRoute, ErrorResponse, unique_query
from app.api.v1.auth import DB, Bearer, Config, Current
from app.schemas.catalogue import (
    CategoriesQuery,
    CategoryCreate,
    CategoryPatch,
    CategoryResponse,
    DetailQuery,
    ListingCreate,
    ListingPatch,
    ListingResponse,
    ListingsQuery,
    Page,
    ProductCreate,
    ProductPatch,
    ProductResponse,
    ProductsQuery,
)
from app.services import catalogue

router = APIRouter(
    prefix="/organizations/{org_id}",
    route_class=CatalogueRoute,
    dependencies=[Depends(unique_query)],
    responses={422: {"model": ErrorResponse}},
)


@router.get("/categories", tags=["categories"])
def list_categories(
    org_id: UUID, db: DB, user: Current, query: Annotated[CategoriesQuery, Query()]
) -> Page[CategoryResponse]:
    return catalogue.list_categories(db, user.id, org_id, query)


@router.post("/categories", tags=["categories"], status_code=201)
def create_category(
    org_id: UUID,
    body: CategoryCreate,
    db: DB,
    cfg: Config,
    token: Bearer,
    request: Request,
    response: Response,
) -> CategoryResponse:
    result = catalogue.create_category(db, cfg, token, org_id, body)
    response.headers["Location"] = request.url_for(
        "get_category", org_id=org_id, category_id=result.id
    ).path
    return result


@router.get("/categories/{category_id}", tags=["categories"])
def get_category(
    org_id: UUID, category_id: UUID, db: DB, user: Current, query: Annotated[DetailQuery, Query()]
) -> CategoryResponse:
    return catalogue.get_category(
        db, user.id, org_id, category_id, include_inactive=query.include_inactive
    )


@router.patch("/categories/{category_id}", tags=["categories"])
def update_category(
    org_id: UUID, category_id: UUID, body: CategoryPatch, db: DB, cfg: Config, token: Bearer
) -> CategoryResponse:
    return catalogue.update_category(db, cfg, token, org_id, category_id, body)


@router.post("/categories/{category_id}/deactivate", tags=["categories"], status_code=204)
def deactivate_category(
    org_id: UUID, category_id: UUID, db: DB, cfg: Config, token: Bearer
) -> None:
    catalogue.deactivate_category(db, cfg, token, org_id, category_id)


@router.get("/products", tags=["products"])
def list_products(
    org_id: UUID, db: DB, user: Current, query: Annotated[ProductsQuery, Query()]
) -> Page[ProductResponse]:
    return catalogue.list_products(db, user.id, org_id, query)


@router.post("/products", tags=["products"], status_code=201)
def create_product(
    org_id: UUID,
    body: ProductCreate,
    db: DB,
    cfg: Config,
    token: Bearer,
    request: Request,
    response: Response,
) -> ProductResponse:
    result = catalogue.create_product(db, cfg, token, org_id, body)
    response.headers["Location"] = request.url_for(
        "get_product", org_id=org_id, product_id=result.id
    ).path
    return result


@router.get("/products/{product_id}", tags=["products"])
def get_product(
    org_id: UUID, product_id: UUID, db: DB, user: Current, query: Annotated[DetailQuery, Query()]
) -> ProductResponse:
    return catalogue.get_product(
        db, user.id, org_id, product_id, include_inactive=query.include_inactive
    )


@router.patch("/products/{product_id}", tags=["products"])
def update_product(
    org_id: UUID, product_id: UUID, body: ProductPatch, db: DB, cfg: Config, token: Bearer
) -> ProductResponse:
    return catalogue.update_product(db, cfg, token, org_id, product_id, body)


@router.post("/products/{product_id}/deactivate", tags=["products"], status_code=204)
def deactivate_product(org_id: UUID, product_id: UUID, db: DB, cfg: Config, token: Bearer) -> None:
    catalogue.deactivate_product(db, cfg, token, org_id, product_id)


@router.get("/stores/{store_id}/products", tags=["store products"])
def list_listings(
    org_id: UUID, store_id: UUID, db: DB, user: Current, query: Annotated[ListingsQuery, Query()]
) -> Page[ListingResponse]:
    return catalogue.list_listings(db, user.id, org_id, store_id, query)


@router.post("/stores/{store_id}/products", tags=["store products"], status_code=201)
def create_listing(
    org_id: UUID,
    store_id: UUID,
    body: ListingCreate,
    db: DB,
    cfg: Config,
    token: Bearer,
    request: Request,
    response: Response,
) -> ListingResponse:
    result = catalogue.create_listing(db, cfg, token, org_id, store_id, body)
    response.headers["Location"] = request.url_for(
        "get_listing", org_id=org_id, store_id=store_id, store_product_id=result.id
    ).path
    return result


@router.get("/stores/{store_id}/products/{store_product_id}", tags=["store products"])
def get_listing(
    org_id: UUID,
    store_id: UUID,
    store_product_id: UUID,
    db: DB,
    user: Current,
    query: Annotated[DetailQuery, Query()],
) -> ListingResponse:
    return catalogue.get_listing(
        db, user.id, org_id, store_id, store_product_id, include_inactive=query.include_inactive
    )


@router.patch("/stores/{store_id}/products/{store_product_id}", tags=["store products"])
def update_listing(
    org_id: UUID,
    store_id: UUID,
    store_product_id: UUID,
    body: ListingPatch,
    db: DB,
    cfg: Config,
    token: Bearer,
) -> ListingResponse:
    return catalogue.update_listing(db, cfg, token, org_id, store_id, store_product_id, body)


@router.post(
    "/stores/{store_id}/products/{store_product_id}/deactivate",
    tags=["store products"],
    status_code=204,
)
def deactivate_listing(
    org_id: UUID, store_id: UUID, store_product_id: UUID, db: DB, cfg: Config, token: Bearer
) -> None:
    catalogue.deactivate_listing(db, cfg, token, org_id, store_id, store_product_id)


@router.post("/stores/{store_id}/products/{store_product_id}/reactivate", tags=["store products"])
def reactivate_listing(
    org_id: UUID, store_id: UUID, store_product_id: UUID, db: DB, cfg: Config, token: Bearer
) -> ListingResponse:
    return catalogue.reactivate_listing(db, cfg, token, org_id, store_id, store_product_id)
