from decimal import Decimal
from uuid import UUID

from sqlalchemy.orm import Session

from app.core.security import AuthSettings
from app.models import Category, Product, StoreProduct
from app.repositories import catalogue, inventory, organizations, procurement
from app.schemas.catalogue import (
    CategoriesQuery,
    CategoryCreate,
    CategoryPatch,
    CategoryResponse,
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
from app.services.authorization import ORG, STORE, ScopeHidden
from app.services.catalogue_access import (
    Access,
    CatalogueError,
    Conflict,
    apply_patch,
    mutation,
    scope,
)


def visible[ActiveRow: (Category, Product, StoreProduct)](
    row: ActiveRow | None, *, include_inactive: bool = False
) -> ActiveRow:
    if row is None or (not row.is_active and not include_inactive):
        raise ScopeHidden
    return row


def active_category_reference(db: Session, org_id: UUID, category_id: UUID) -> None:
    row = visible(catalogue.category(db, org_id, category_id), include_inactive=True)
    if not row.is_active:
        raise Conflict("inactive_category", "Category is inactive")


def active_product_reference(db: Session, org_id: UUID, product_id: UUID) -> None:
    row = visible(catalogue.product(db, org_id, product_id), include_inactive=True)
    if not row.is_active:
        raise Conflict("inactive_product", "Product is inactive")
    active_category_reference(db, org_id, row.category_id)


def product_detail(
    db: Session, org_id: UUID, product_id: UUID, *, include_inactive: bool, lock: bool = False
) -> Product:
    row = visible(
        catalogue.product(db, org_id, product_id, lock=lock), include_inactive=include_inactive
    )
    visible(catalogue.category(db, org_id, row.category_id))
    return row


def listing_detail(
    db: Session,
    org_id: UUID,
    store_id: UUID,
    listing_id: UUID,
    *,
    include_inactive: bool,
    lock: bool = False,
) -> StoreProduct:
    row = visible(
        catalogue.listing(db, org_id, store_id, listing_id, lock=lock),
        include_inactive=include_inactive,
    )
    product_detail(db, org_id, row.product_id, include_inactive=False)
    return row


def list_categories(
    db: Session, user_id: UUID, org_id: UUID, query: CategoriesQuery
) -> Page[CategoryResponse]:
    scope(db, user_id, org_id).require_org("org.catalog.read")
    rows, total = catalogue.category_page(
        db,
        org_id,
        query,
        organizations.active_org_grant(
            org_id, user_id, {role for role, grants in ORG.items() if "org.catalog.read" in grants}
        ),
    )
    return Page(
        items=[CategoryResponse.model_validate(row) for row in rows],
        total=total,
        limit=query.limit,
        offset=query.offset,
    )


def get_category(
    db: Session, user_id: UUID, org_id: UUID, category_id: UUID, *, include_inactive: bool
) -> CategoryResponse:
    scope(db, user_id, org_id).require_org("org.catalog.read")
    return CategoryResponse.model_validate(
        visible(catalogue.category(db, org_id, category_id), include_inactive=include_inactive)
    )


def create_category(
    db: Session, cfg: AuthSettings, token: str, org_id: UUID, body: CategoryCreate
) -> CategoryResponse:
    with mutation(db, cfg, token, org_id) as access:
        access.require_org("org.catalog.write")
        row = Category(organization_id=org_id, **body.model_dump())
        db.add(row)
        db.flush()
        return CategoryResponse.model_validate(row)


def update_category(
    db: Session, cfg: AuthSettings, token: str, org_id: UUID, category_id: UUID, body: CategoryPatch
) -> CategoryResponse:
    with mutation(db, cfg, token, org_id) as access:
        row = visible(catalogue.category(db, org_id, category_id, lock=True))
        access.require_org("org.catalog.write")
        apply_patch(row, body)
        db.flush()
        return CategoryResponse.model_validate(row)


def deactivate_category(
    db: Session, cfg: AuthSettings, token: str, org_id: UUID, category_id: UUID
) -> None:
    with mutation(db, cfg, token, org_id) as access:
        row = visible(catalogue.category(db, org_id, category_id, lock=True), include_inactive=True)
        access.require_org("org.catalog.write")
        if row.is_active and inventory.has_stock(db, org_id, category_id=category_id):
            raise Conflict("category_has_stock", "Category has positive physical inventory")
        if row.is_active and catalogue.category_has_active_products(db, org_id, category_id):
            raise Conflict("category_in_use", "Category has active products")
        row.is_active = False


def list_products(
    db: Session, user_id: UUID, org_id: UUID, query: ProductsQuery
) -> Page[ProductResponse]:
    scope(db, user_id, org_id).require_org("org.catalog.read")
    rows, total = catalogue.product_page(
        db,
        org_id,
        query,
        organizations.active_org_grant(
            org_id, user_id, {role for role, grants in ORG.items() if "org.catalog.read" in grants}
        ),
    )
    return Page(
        items=[ProductResponse.model_validate(row) for row in rows],
        total=total,
        limit=query.limit,
        offset=query.offset,
    )


def get_product(
    db: Session, user_id: UUID, org_id: UUID, product_id: UUID, *, include_inactive: bool
) -> ProductResponse:
    scope(db, user_id, org_id).require_org("org.catalog.read")
    return ProductResponse.model_validate(
        product_detail(db, org_id, product_id, include_inactive=include_inactive)
    )


def create_product(
    db: Session, cfg: AuthSettings, token: str, org_id: UUID, body: ProductCreate
) -> ProductResponse:
    with mutation(db, cfg, token, org_id) as access:
        access.require_org("org.catalog.write")
        active_category_reference(db, org_id, body.category_id)
        row = Product(organization_id=org_id, **body.model_dump())
        db.add(row)
        db.flush()
        return ProductResponse.model_validate(row)


def update_product(
    db: Session, cfg: AuthSettings, token: str, org_id: UUID, product_id: UUID, body: ProductPatch
) -> ProductResponse:
    with mutation(db, cfg, token, org_id) as access:
        row = product_detail(db, org_id, product_id, include_inactive=False, lock=True)
        access.require_org("org.catalog.write")
        if body.category_id is not None:
            active_category_reference(db, org_id, body.category_id)
        apply_patch(row, body)
        db.flush()
        return ProductResponse.model_validate(row)


def deactivate_product(
    db: Session, cfg: AuthSettings, token: str, org_id: UUID, product_id: UUID
) -> None:
    with mutation(db, cfg, token, org_id) as access:
        row = product_detail(db, org_id, product_id, include_inactive=True, lock=True)
        access.require_org("org.catalog.write")
        if row.is_active and inventory.has_stock(db, org_id, product_id=product_id):
            raise Conflict("product_has_stock", "Product has positive physical inventory")
        if row.is_active and catalogue.product_has_active_listings(db, org_id, product_id):
            raise Conflict("product_in_use", "Product has an active listing in an active store")
        if row.is_active and procurement.outstanding_items(db, org_id, product_id=product_id):
            raise Conflict("product_has_open_orders", "Product has outstanding purchase orders")
        row.is_active = False


def require_listing_store(db: Session, access: Access, org_id: UUID, store_id: UUID) -> None:
    access.visible_store(organizations.store(db, org_id, store_id))
    access.require_store("store.catalog.read")


def list_listings(
    db: Session, user_id: UUID, org_id: UUID, store_id: UUID, query: ListingsQuery
) -> Page[ListingResponse]:
    require_listing_store(db, scope(db, user_id, org_id, store_id), org_id, store_id)
    rows, total = catalogue.listing_page(
        db,
        org_id,
        store_id,
        query,
        organizations.active_store_grant(
            org_id,
            store_id,
            user_id,
            {role for role, grants in STORE.items() if "store.catalog.read" in grants},
        ),
    )
    return Page(
        items=[ListingResponse.model_validate(row) for row in rows],
        total=total,
        limit=query.limit,
        offset=query.offset,
    )


def get_listing(
    db: Session,
    user_id: UUID,
    org_id: UUID,
    store_id: UUID,
    listing_id: UUID,
    *,
    include_inactive: bool,
) -> ListingResponse:
    require_listing_store(db, scope(db, user_id, org_id, store_id), org_id, store_id)
    return ListingResponse.model_validate(
        listing_detail(db, org_id, store_id, listing_id, include_inactive=include_inactive)
    )


def validate_thresholds(
    reorder_point: Decimal, safety_stock: Decimal, max_stock: Decimal | None
) -> None:
    if max_stock is not None and max_stock < max(reorder_point, safety_stock):
        raise CatalogueError(422, "invalid_stock_thresholds", "Maximum stock is below a threshold")


def create_listing(
    db: Session, cfg: AuthSettings, token: str, org_id: UUID, store_id: UUID, body: ListingCreate
) -> ListingResponse:
    with mutation(db, cfg, token, org_id, store_id) as access:
        require_listing_store(db, access, org_id, store_id)
        access.require_store("store.catalog.write")
        active_product_reference(db, org_id, body.product_id)
        validate_thresholds(body.reorder_point, body.safety_stock, body.max_stock)
        row = StoreProduct(organization_id=org_id, store_id=store_id, **body.model_dump())
        db.add(row)
        db.flush()
        return ListingResponse.model_validate(row)


def update_listing(
    db: Session,
    cfg: AuthSettings,
    token: str,
    org_id: UUID,
    store_id: UUID,
    listing_id: UUID,
    body: ListingPatch,
) -> ListingResponse:
    with mutation(db, cfg, token, org_id, store_id) as access:
        require_listing_store(db, access, org_id, store_id)
        row = listing_detail(db, org_id, store_id, listing_id, include_inactive=False, lock=True)
        access.require_store("store.catalog.write")
        apply_patch(row, body)
        validate_thresholds(row.reorder_point, row.safety_stock, row.max_stock)
        db.flush()
        return ListingResponse.model_validate(row)


def deactivate_listing(
    db: Session, cfg: AuthSettings, token: str, org_id: UUID, store_id: UUID, listing_id: UUID
) -> None:
    with mutation(db, cfg, token, org_id, store_id) as access:
        require_listing_store(db, access, org_id, store_id)
        row = listing_detail(db, org_id, store_id, listing_id, include_inactive=True, lock=True)
        access.require_store("store.catalog.write")
        if row.is_active and inventory.has_stock(
            db, org_id, store_id=store_id, listing_id=listing_id
        ):
            raise Conflict("listing_has_stock", "Listing has positive physical inventory")
        if row.is_active and procurement.outstanding_items(db, org_id, listing=row):
            raise Conflict("listing_has_open_orders", "Listing has outstanding purchase orders")
        row.is_active = False


def reactivate_listing(
    db: Session, cfg: AuthSettings, token: str, org_id: UUID, store_id: UUID, listing_id: UUID
) -> ListingResponse:
    with mutation(db, cfg, token, org_id, store_id) as access:
        require_listing_store(db, access, org_id, store_id)
        row = listing_detail(db, org_id, store_id, listing_id, include_inactive=True, lock=True)
        access.require_store("store.catalog.write")
        row.is_active = True
        db.flush()
        return ListingResponse.model_validate(row)
