from collections.abc import Sequence
from datetime import date
from decimal import Decimal
from uuid import UUID

from sqlalchemy import Select, and_, func, select
from sqlalchemy.orm import Session

from app.models import Category, Product, Sale, SaleItem, StoreProduct
from app.repositories.analytics import PRODUCT_JOIN, EventScope


def active_listing(
    db: Session, org_id: UUID, store_id: UUID, listing_id: UUID
) -> tuple[StoreProduct, Product] | None:
    return (
        db.execute(
            select(StoreProduct, Product)
            .join(Product, PRODUCT_JOIN)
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
                StoreProduct.id == listing_id,
                StoreProduct.is_active,
                Product.is_active,
                Category.is_active,
            )
        )
        .tuples()
        .one_or_none()
    )


def daily_sales_query(scope: EventScope, listing_id: UUID) -> Select[tuple[date, Decimal]]:
    if scope.store_id is None:
        raise ValueError("Forecast history requires a store scope")
    # Evaluate the bounded timestamp scan once even when catalogue or sales statistics are sparse.
    headers = (
        select(
            Sale.id,
            Sale.organization_id,
            Sale.store_id,
            scope.local_date(Sale.sold_at).label("day"),
        )
        .where(
            Sale.organization_id == scope.org_id,
            Sale.store_id == scope.store_id,
            scope.dates(Sale.sold_at),
        )
        .cte("forecast_sales")
        .prefix_with("MATERIALIZED", dialect="postgresql")
    )
    day = headers.c.day
    return (
        select(day, func.sum(SaleItem.quantity))
        .select_from(SaleItem)
        .join(
            headers,
            and_(
                SaleItem.organization_id == headers.c.organization_id,
                SaleItem.store_id == headers.c.store_id,
                SaleItem.sale_id == headers.c.id,
            ),
        )
        .where(
            SaleItem.organization_id == scope.org_id,
            SaleItem.store_id == scope.store_id,
            SaleItem.store_product_id == listing_id,
        )
        .group_by(day)
        .order_by(day)
    )


def daily_sales(db: Session, scope: EventScope, listing_id: UUID) -> Sequence[tuple[date, Decimal]]:
    return db.execute(daily_sales_query(scope, listing_id)).tuples().all()
