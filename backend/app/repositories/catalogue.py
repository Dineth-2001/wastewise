from uuid import UUID

from sqlalchemy import ColumnElement, and_, func, select
from sqlalchemy.orm import InstrumentedAttribute, Session

from app.models import Category, Product, Store, StoreProduct
from app.repositories.pages import Eligible, fetch_page, search
from app.schemas.catalogue import CategoriesQuery, ListingsQuery, ProductsQuery, StatusQuery


def status_filter(
    statement: Eligible, active: InstrumentedAttribute[bool], query: StatusQuery
) -> Eligible:
    if query.status == "all":
        return statement
    return statement.where(active == (query.status == "active"))


def category(
    db: Session, org_id: UUID, category_id: UUID, *, lock: bool = False
) -> Category | None:
    statement = select(Category).where(
        Category.organization_id == org_id, Category.id == category_id
    )
    if lock:
        statement = statement.with_for_update().execution_options(populate_existing=True)
    return db.scalar(statement)


def product(db: Session, org_id: UUID, product_id: UUID, *, lock: bool = False) -> Product | None:
    statement = select(Product).where(Product.organization_id == org_id, Product.id == product_id)
    if lock:
        statement = statement.with_for_update().execution_options(populate_existing=True)
    return db.scalar(statement)


def listing(
    db: Session, org_id: UUID, store_id: UUID, listing_id: UUID, *, lock: bool = False
) -> StoreProduct | None:
    statement = select(StoreProduct).where(
        StoreProduct.organization_id == org_id,
        StoreProduct.store_id == store_id,
        StoreProduct.id == listing_id,
    )
    if lock:
        statement = statement.with_for_update().execution_options(populate_existing=True)
    return db.scalar(statement)


def category_has_active_products(db: Session, org_id: UUID, category_id: UUID) -> bool:
    return bool(
        db.scalar(
            select(
                select(Product.id)
                .where(
                    Product.organization_id == org_id,
                    Product.category_id == category_id,
                    Product.is_active,
                )
                .exists()
            )
        )
    )


def product_has_active_listings(db: Session, org_id: UUID, product_id: UUID) -> bool:
    return bool(
        db.scalar(
            select(
                select(StoreProduct.id)
                .join(
                    Store,
                    and_(
                        Store.organization_id == StoreProduct.organization_id,
                        Store.id == StoreProduct.store_id,
                    ),
                )
                .where(
                    StoreProduct.organization_id == org_id,
                    StoreProduct.product_id == product_id,
                    StoreProduct.is_active,
                    Store.is_active,
                )
                .exists()
            )
        )
    )


def category_page(
    db: Session, org_id: UUID, query: CategoriesQuery, visibility: ColumnElement[bool]
) -> tuple[list[Category], int]:
    sort = {"name": func.lower(Category.name), "created_at": Category.created_at}[query.sort]
    eligible: Eligible = select(Category.id, sort.label("sort_key")).where(
        Category.organization_id == org_id, visibility
    )
    eligible = status_filter(eligible, Category.is_active, query)
    if query.q is not None:
        eligible = eligible.where(search(query.q, Category.name))
    return fetch_page(db, Category, Category.id, eligible, query)


def product_page(
    db: Session, org_id: UUID, query: ProductsQuery, visibility: ColumnElement[bool]
) -> tuple[list[Product], int]:
    sort = {"name": func.lower(Product.name), "sku": Product.sku, "created_at": Product.created_at}[
        query.sort
    ]
    eligible: Eligible = (
        select(Product.id, sort.label("sort_key"))
        .join(
            Category,
            and_(
                Category.organization_id == Product.organization_id,
                Category.id == Product.category_id,
            ),
        )
        .where(Product.organization_id == org_id, Category.is_active, visibility)
    )
    eligible = status_filter(eligible, Product.is_active, query)
    if query.q is not None:
        eligible = eligible.where(search(query.q, Product.name, Product.sku, Product.barcode))
    if query.category_id is not None:
        eligible = eligible.where(Product.category_id == query.category_id)
    if query.unit_of_measure is not None:
        eligible = eligible.where(Product.unit_of_measure == query.unit_of_measure)
    if query.is_perishable is not None:
        eligible = eligible.where(Product.is_perishable == query.is_perishable)
    return fetch_page(db, Product, Product.id, eligible, query)


def listing_page(
    db: Session, org_id: UUID, store_id: UUID, query: ListingsQuery, visibility: ColumnElement[bool]
) -> tuple[list[StoreProduct], int]:
    sort = {
        "sku": Product.sku,
        "selling_price": StoreProduct.selling_price,
        "created_at": StoreProduct.created_at,
    }[query.sort]
    eligible: Eligible = (
        select(StoreProduct.id, sort.label("sort_key"))
        .join(
            Product,
            and_(
                Product.organization_id == StoreProduct.organization_id,
                Product.id == StoreProduct.product_id,
            ),
        )
        .join(
            Category,
            and_(
                Category.organization_id == Product.organization_id,
                Category.id == Product.category_id,
            ),
        )
        .where(
            StoreProduct.organization_id == org_id,
            StoreProduct.store_id == store_id,
            Product.is_active,
            Category.is_active,
            visibility,
        )
    )
    eligible = status_filter(eligible, StoreProduct.is_active, query)
    if query.q is not None:
        eligible = eligible.where(search(query.q, Product.name, Product.sku, Product.barcode))
    if query.product_id is not None:
        eligible = eligible.where(StoreProduct.product_id == query.product_id)
    return fetch_page(db, StoreProduct, StoreProduct.id, eligible, query)
