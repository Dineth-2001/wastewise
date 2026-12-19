from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response

from app.api.catalogue import CatalogueRoute, ErrorResponse, unique_query
from app.api.v1.auth import DB, Bearer, Config, Current
from app.schemas.catalogue import DetailQuery, Page
from app.schemas.procurement import (
    EligibleProduct,
    EligibleProductsQuery,
    EligibleSupplier,
    EligibleSuppliersQuery,
    ItemCreate,
    ItemPatch,
    ItemResponse,
    OrderCreate,
    OrderDetail,
    OrderDetailQuery,
    OrderPatch,
    OrderResponse,
    OrdersQuery,
    SupplierCreate,
    SupplierPatch,
    SupplierResponse,
    SuppliersQuery,
    TermsCreate,
    TermsPatch,
    TermsQuery,
    TermsResponse,
)
from app.services import procurement

router = APIRouter(
    prefix="/organizations/{org_id}",
    route_class=CatalogueRoute,
    dependencies=[Depends(unique_query)],
    responses={422: {"model": ErrorResponse}},
)


@router.get("/suppliers", tags=["suppliers"])
def list_suppliers(
    org_id: UUID, db: DB, user: Current, query: Annotated[SuppliersQuery, Query()]
) -> Page[SupplierResponse]:
    return procurement.list_suppliers(db, user.id, org_id, query)


@router.post("/suppliers", tags=["suppliers"], status_code=201)
def create_supplier(
    org_id: UUID,
    body: SupplierCreate,
    db: DB,
    cfg: Config,
    token: Bearer,
    request: Request,
    response: Response,
) -> SupplierResponse:
    result = procurement.create_supplier(db, cfg, token, org_id, body)
    response.headers["Location"] = request.url_for(
        "get_supplier", org_id=org_id, supplier_id=result.id
    ).path
    return result


@router.get("/suppliers/{supplier_id}", tags=["suppliers"])
def get_supplier(
    org_id: UUID, supplier_id: UUID, db: DB, user: Current, query: Annotated[DetailQuery, Query()]
) -> SupplierResponse:
    return procurement.get_supplier(db, user.id, org_id, supplier_id, query.include_inactive)


@router.patch("/suppliers/{supplier_id}", tags=["suppliers"])
def update_supplier(
    org_id: UUID, supplier_id: UUID, body: SupplierPatch, db: DB, cfg: Config, token: Bearer
) -> SupplierResponse:
    return procurement.update_supplier(db, cfg, token, org_id, supplier_id, body)


@router.post("/suppliers/{supplier_id}/deactivate", tags=["suppliers"], status_code=204)
def deactivate_supplier(
    org_id: UUID, supplier_id: UUID, db: DB, cfg: Config, token: Bearer
) -> None:
    procurement.deactivate_supplier(db, cfg, token, org_id, supplier_id)


@router.get("/suppliers/{supplier_id}/products", tags=["suppliers"])
def list_terms(
    org_id: UUID, supplier_id: UUID, db: DB, user: Current, query: Annotated[TermsQuery, Query()]
) -> Page[TermsResponse]:
    return procurement.list_terms(db, user.id, org_id, supplier_id, query)


@router.post("/suppliers/{supplier_id}/products", tags=["suppliers"], status_code=201)
def create_terms(
    org_id: UUID,
    supplier_id: UUID,
    body: TermsCreate,
    db: DB,
    cfg: Config,
    token: Bearer,
    request: Request,
    response: Response,
) -> TermsResponse:
    result = procurement.create_terms(db, cfg, token, org_id, supplier_id, body)
    response.headers["Location"] = request.url_for(
        "get_terms", org_id=org_id, supplier_id=supplier_id, supplier_product_id=result.id
    ).path
    return result


@router.get("/suppliers/{supplier_id}/products/{supplier_product_id}", tags=["suppliers"])
def get_terms(
    org_id: UUID,
    supplier_id: UUID,
    supplier_product_id: UUID,
    db: DB,
    user: Current,
    query: Annotated[DetailQuery, Query()],
) -> TermsResponse:
    return procurement.get_terms(
        db, user.id, org_id, supplier_id, supplier_product_id, query.include_inactive
    )


@router.patch("/suppliers/{supplier_id}/products/{supplier_product_id}", tags=["suppliers"])
def update_terms(
    org_id: UUID,
    supplier_id: UUID,
    supplier_product_id: UUID,
    body: TermsPatch,
    db: DB,
    cfg: Config,
    token: Bearer,
) -> TermsResponse:
    return procurement.update_terms(db, cfg, token, org_id, supplier_id, supplier_product_id, body)


@router.post(
    "/suppliers/{supplier_id}/products/{supplier_product_id}/deactivate",
    tags=["suppliers"],
    status_code=204,
)
def deactivate_terms(
    org_id: UUID, supplier_id: UUID, supplier_product_id: UUID, db: DB, cfg: Config, token: Bearer
) -> None:
    procurement.set_terms_active(
        db, cfg, token, org_id, supplier_id, supplier_product_id, active=False
    )


@router.post(
    "/suppliers/{supplier_id}/products/{supplier_product_id}/reactivate", tags=["suppliers"]
)
def reactivate_terms(
    org_id: UUID, supplier_id: UUID, supplier_product_id: UUID, db: DB, cfg: Config, token: Bearer
) -> TermsResponse:
    return procurement.set_terms_active(
        db, cfg, token, org_id, supplier_id, supplier_product_id, active=True
    )


@router.get("/stores/{store_id}/procurement/suppliers", tags=["procurement lookup"])
def list_eligible_suppliers(
    org_id: UUID,
    store_id: UUID,
    db: DB,
    user: Current,
    query: Annotated[EligibleSuppliersQuery, Query()],
) -> Page[EligibleSupplier]:
    return procurement.list_eligible_suppliers(db, user.id, org_id, store_id, query)


@router.get(
    "/stores/{store_id}/procurement/suppliers/{supplier_id}/products", tags=["procurement lookup"]
)
def list_eligible_products(
    org_id: UUID,
    store_id: UUID,
    supplier_id: UUID,
    db: DB,
    user: Current,
    query: Annotated[EligibleProductsQuery, Query()],
) -> Page[EligibleProduct]:
    return procurement.list_eligible_products(db, user.id, org_id, store_id, supplier_id, query)


@router.get("/stores/{store_id}/purchase-orders", tags=["purchase orders"])
def list_orders(
    org_id: UUID, store_id: UUID, db: DB, user: Current, query: Annotated[OrdersQuery, Query()]
) -> Page[OrderResponse]:
    return procurement.list_orders(db, user.id, org_id, store_id, query)


@router.post("/stores/{store_id}/purchase-orders", tags=["purchase orders"], status_code=201)
def create_order(
    org_id: UUID,
    store_id: UUID,
    body: OrderCreate,
    db: DB,
    cfg: Config,
    token: Bearer,
    request: Request,
    response: Response,
) -> OrderResponse:
    result = procurement.create_order(db, cfg, token, org_id, store_id, body)
    response.headers["Location"] = request.url_for(
        "get_order", org_id=org_id, store_id=store_id, order_id=result.id
    ).path
    return result


@router.get("/stores/{store_id}/purchase-orders/{order_id}", tags=["purchase orders"])
def get_order(
    org_id: UUID,
    store_id: UUID,
    order_id: UUID,
    db: DB,
    user: Current,
    query: Annotated[OrderDetailQuery, Query()],
) -> OrderDetail:
    return procurement.get_order(db, user.id, org_id, store_id, order_id, query)


@router.patch("/stores/{store_id}/purchase-orders/{order_id}", tags=["purchase orders"])
def update_order(
    org_id: UUID,
    store_id: UUID,
    order_id: UUID,
    body: OrderPatch,
    db: DB,
    cfg: Config,
    token: Bearer,
) -> OrderResponse:
    return procurement.update_order(db, cfg, token, org_id, store_id, order_id, body)


@router.post(
    "/stores/{store_id}/purchase-orders/{order_id}/items", tags=["purchase orders"], status_code=201
)
def create_item(
    org_id: UUID,
    store_id: UUID,
    order_id: UUID,
    body: ItemCreate,
    db: DB,
    cfg: Config,
    token: Bearer,
    request: Request,
    response: Response,
) -> ItemResponse:
    result = procurement.create_item(db, cfg, token, org_id, store_id, order_id, body)
    response.headers["Location"] = request.url_for(
        "get_order", org_id=org_id, store_id=store_id, order_id=order_id
    ).path
    return result


@router.patch(
    "/stores/{store_id}/purchase-orders/{order_id}/items/{item_id}", tags=["purchase orders"]
)
def update_item(
    org_id: UUID,
    store_id: UUID,
    order_id: UUID,
    item_id: UUID,
    body: ItemPatch,
    db: DB,
    cfg: Config,
    token: Bearer,
) -> ItemResponse:
    return procurement.update_item(db, cfg, token, org_id, store_id, order_id, item_id, body)


@router.delete(
    "/stores/{store_id}/purchase-orders/{order_id}/items/{item_id}",
    tags=["purchase orders"],
    status_code=204,
)
def remove_item(
    org_id: UUID, store_id: UUID, order_id: UUID, item_id: UUID, db: DB, cfg: Config, token: Bearer
) -> None:
    procurement.remove_item(db, cfg, token, org_id, store_id, order_id, item_id)


@router.post("/stores/{store_id}/purchase-orders/{order_id}/submit", tags=["purchase orders"])
def submit_order(
    org_id: UUID, store_id: UUID, order_id: UUID, db: DB, cfg: Config, token: Bearer
) -> OrderResponse:
    return procurement.submit_order(db, cfg, token, org_id, store_id, order_id)


@router.post("/stores/{store_id}/purchase-orders/{order_id}/cancel", tags=["purchase orders"])
def cancel_order(
    org_id: UUID, store_id: UUID, order_id: UUID, db: DB, cfg: Config, token: Bearer
) -> OrderResponse:
    return procurement.cancel_order(db, cfg, token, org_id, store_id, order_id)
