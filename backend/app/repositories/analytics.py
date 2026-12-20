from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from uuid import UUID

from sqlalchemy import Date, DateTime, and_, cast, func, literal, select, true
from sqlalchemy.engine import RowMapping
from sqlalchemy.orm import InstrumentedAttribute, Session
from sqlalchemy.sql.elements import ColumnElement
from sqlalchemy.sql.selectable import CTE

from app.models import Product, Sale, SaleAllocation, SaleItem, Store, StoreProduct, WasteRecord
from app.schemas.analytics import Granularity


@dataclass(frozen=True)
class EventScope:
    org_id: UUID
    store_id: UUID | None
    include_retired: bool
    timezone: str
    start: date
    end: date
    reference_at: datetime

    def stores(self) -> ColumnElement[bool]:
        predicate = Store.organization_id == self.org_id
        if self.store_id is not None:
            predicate = predicate & (Store.id == self.store_id)
        if not self.include_retired:
            predicate = predicate & Store.is_active
        return predicate

    def local_date(self, instant: InstrumentedAttribute[datetime]) -> ColumnElement[date]:
        return cast(func.timezone(self.timezone, instant), Date)

    def dates(self, instant: InstrumentedAttribute[datetime]) -> ColumnElement[bool]:
        # IANA UTC offsets have magnitude below one day. The padded UTC
        # envelope is only an index bound. Local calendar membership is exact.
        padding = timedelta(days=int(self.timezone != "UTC"))
        lower = datetime.combine(self.start - padding, time.min, UTC)
        upper = datetime.combine(self.end + padding, time.min, UTC)
        predicate = (instant >= lower) & (instant < upper) & (instant <= self.reference_at)
        if self.timezone != "UTC":
            local = self.local_date(instant)
            predicate = predicate & (local >= self.start) & (local < self.end)
        return predicate

    def bucket(
        self, instant: InstrumentedAttribute[datetime], granularity: Granularity | None
    ) -> ColumnElement[date]:
        if granularity is None:
            return cast(literal(None), Date)
        local = self.local_date(instant)
        if granularity == "week":
            return cast(func.date_trunc("week", local.cast(DateTime())), Date)
        return local


def local_date(db: Session, instant: datetime, timezone: str) -> date:
    result = db.scalar(
        select(cast(func.timezone(timezone, literal(instant, type_=DateTime(timezone=True))), Date))
    )
    assert result is not None
    return result


def listing_join(
    org: ColumnElement[UUID] | InstrumentedAttribute[UUID],
    store: ColumnElement[UUID] | InstrumentedAttribute[UUID],
    listing: ColumnElement[UUID] | InstrumentedAttribute[UUID],
) -> ColumnElement[bool]:
    return and_(
        StoreProduct.organization_id == org,
        StoreProduct.store_id == store,
        StoreProduct.id == listing,
    )


PRODUCT_JOIN = and_(
    Product.organization_id == StoreProduct.organization_id,
    Product.id == StoreProduct.product_id,
)


def sale_headers(scope: EventScope, granularity: Granularity | None = None) -> CTE:
    return (
        select(
            Sale.id,
            Sale.organization_id,
            Sale.store_id,
            Sale.currency_code,
            scope.bucket(Sale.sold_at, granularity).label("bucket"),
        )
        .select_from(Sale)
        .join(Store, and_(Store.id == Sale.store_id, Store.organization_id == Sale.organization_id))
        .where(scope.stores(), Sale.organization_id == scope.org_id, scope.dates(Sale.sold_at))
        .cte("report_sales")
    )


def sales_metrics(
    db: Session, scope: EventScope, granularity: Granularity | None
) -> tuple[list[RowMapping], list[RowMapping], list[RowMapping]]:
    headers = sale_headers(scope, granularity)
    items = (
        select(
            SaleItem.id,
            SaleItem.organization_id,
            SaleItem.store_id,
            SaleItem.store_product_id,
            SaleItem.sale_id,
            SaleItem.quantity,
            SaleItem.unit_selling_price,
            SaleItem.unit_list_price,
            headers.c.bucket,
            headers.c.currency_code,
        )
        .select_from(SaleItem)
        .join(
            headers,
            and_(
                headers.c.id == SaleItem.sale_id,
                headers.c.organization_id == SaleItem.organization_id,
                headers.c.store_id == SaleItem.store_id,
            ),
        )
        .cte("report_items")
    )
    # Each allocation participates once. Check coverage at the item grain
    # before summing prices at the sale grain.
    allocated = (
        select(
            items.c.id.label("item_id"),
            items.c.organization_id,
            items.c.store_id,
            SaleAllocation.acquisition_currency_code.label("currency"),
            SaleAllocation.acquisition_cost_origin.label("origin"),
            func.sum(SaleAllocation.quantity).label("quantity"),
            func.sum(SaleAllocation.quantity * SaleAllocation.unit_acquisition_cost).label("cost"),
        )
        .select_from(items)
        .join(
            SaleAllocation,
            and_(
                SaleAllocation.sale_item_id == items.c.id,
                SaleAllocation.organization_id == items.c.organization_id,
                SaleAllocation.store_id == items.c.store_id,
                SaleAllocation.store_product_id == items.c.store_product_id,
            ),
        )
        .group_by(items.c.id, items.c.organization_id, items.c.store_id, "currency", "origin")
        .cte("allocated")
    )
    coverage = (
        select(
            allocated.c.item_id,
            allocated.c.organization_id,
            allocated.c.store_id,
            func.sum(allocated.c.quantity).label("quantity"),
        )
        .group_by(allocated.c.item_id, allocated.c.organization_id, allocated.c.store_id)
        .subquery()
    )
    by_sale = (
        select(
            items.c.sale_id,
            items.c.organization_id,
            items.c.store_id,
            func.sum(items.c.quantity * items.c.unit_selling_price).label("revenue"),
            func.sum(items.c.quantity * items.c.unit_list_price).label("list_value"),
            func.bool_or(items.c.quantity.is_distinct_from(coverage.c.quantity)).label(
                "incomplete"
            ),
        )
        .select_from(
            items.outerjoin(
                coverage,
                and_(
                    coverage.c.item_id == items.c.id,
                    coverage.c.organization_id == items.c.organization_id,
                    coverage.c.store_id == items.c.store_id,
                ),
            )
        )
        .group_by(items.c.sale_id, items.c.organization_id, items.c.store_id)
        .subquery()
    )
    totals = (
        select(
            headers.c.bucket,
            headers.c.currency_code,
            func.count().label("transaction_count"),
            func.count().filter(by_sale.c.list_value > by_sale.c.revenue).label("discounted"),
            func.coalesce(func.sum(by_sale.c.revenue), 0).label("revenue"),
            func.coalesce(func.sum(by_sale.c.list_value), 0).label("list_value"),
            func.bool_or(by_sale.c.sale_id.is_(None) | by_sale.c.incomplete).label("incomplete"),
        )
        .select_from(
            headers.outerjoin(
                by_sale,
                and_(
                    by_sale.c.sale_id == headers.c.id,
                    by_sale.c.organization_id == headers.c.organization_id,
                    by_sale.c.store_id == headers.c.store_id,
                ),
            )
        )
        .group_by(headers.c.bucket, headers.c.currency_code)
    )
    costs = (
        select(
            items.c.bucket,
            items.c.currency_code,
            allocated.c.currency,
            allocated.c.origin,
            func.sum(allocated.c.cost).label("cost"),
        )
        .select_from(
            items.join(
                allocated,
                and_(
                    allocated.c.item_id == items.c.id,
                    allocated.c.organization_id == items.c.organization_id,
                    allocated.c.store_id == items.c.store_id,
                ),
            )
        )
        .group_by(items.c.bucket, items.c.currency_code, allocated.c.currency, allocated.c.origin)
    )
    units = (
        select(
            items.c.bucket,
            Product.unit_of_measure.label("unit"),
            func.sum(items.c.quantity).label("quantity"),
        )
        .select_from(
            items.join(
                StoreProduct,
                listing_join(
                    items.c.organization_id,
                    items.c.store_id,
                    items.c.store_product_id,
                ),
            ).join(Product, PRODUCT_JOIN)
        )
        .group_by(items.c.bucket, Product.unit_of_measure)
    )
    return (
        list(db.execute(totals).mappings()),
        list(db.execute(costs).mappings()),
        list(db.execute(units).mappings()),
    )


def waste_facts(scope: EventScope, granularity: Granularity | None = None) -> CTE:
    waste = WasteRecord
    return (
        select(
            StoreProduct.product_id,
            waste.quantity,
            waste.reason,
            waste.acquisition_currency_code.label("currency"),
            waste.acquisition_cost_origin.label("origin"),
            (waste.quantity * waste.unit_acquisition_cost).label("cost"),
            scope.bucket(waste.wasted_at, granularity).label("bucket"),
        )
        .select_from(waste)
        .join(
            Store, and_(Store.id == waste.store_id, Store.organization_id == waste.organization_id)
        )
        .join(
            StoreProduct,
            listing_join(waste.organization_id, waste.store_id, waste.store_product_id),
        )
        .where(scope.stores(), waste.organization_id == scope.org_id, scope.dates(waste.wasted_at))
        .cte("report_waste")
    )


def waste_metrics(
    db: Session,
    scope: EventScope,
    granularity: Granularity | None = None,
    *,
    by_reason: bool = False,
) -> list[RowMapping]:
    facts = waste_facts(scope, granularity)
    group = facts.c.reason if by_reason else facts.c.bucket
    query = (
        select(
            group.label("bucket"),
            Product.unit_of_measure.label("unit"),
            facts.c.currency,
            facts.c.origin,
            func.count().label("record_count"),
            func.sum(facts.c.quantity).label("quantity"),
            func.sum(facts.c.cost).label("cost"),
        )
        .select_from(
            facts.join(
                Product,
                and_(Product.id == facts.c.product_id, Product.organization_id == scope.org_id),
            )
        )
        .group_by(group, Product.unit_of_measure, facts.c.currency, facts.c.origin)
    )
    return list(db.execute(query).mappings())


def waste_ranking(
    db: Session, scope: EventScope, currency: str, limit: int, offset: int
) -> tuple[list[RowMapping], int]:
    facts = waste_facts(scope)
    ranked = (
        select(facts.c.product_id, func.sum(facts.c.cost).label("ranked_cost"))
        .where(facts.c.currency == currency)
        .group_by(facts.c.product_id)
        .cte("ranked")
    )
    total = select(func.count().label("total")).select_from(ranked).subquery()
    page = (
        select(ranked)
        .order_by(ranked.c.ranked_cost.desc(), ranked.c.product_id)
        .limit(limit)
        .offset(offset)
        .cte("ranking_page")
    )
    provenance = (
        select(
            facts.c.product_id,
            facts.c.origin,
            func.sum(facts.c.cost).filter(facts.c.currency == currency).label("ranked_subtotal"),
            func.count().label("record_count"),
            func.sum(facts.c.quantity).label("waste_quantity"),
        )
        .select_from(facts.join(page, page.c.product_id == facts.c.product_id))
        .group_by(facts.c.product_id, facts.c.origin)
        .subquery()
    )
    headers = sale_headers(scope)
    sold = (
        select(StoreProduct.product_id, func.sum(SaleItem.quantity).label("sold_quantity"))
        .select_from(SaleItem)
        .join(
            headers,
            and_(
                headers.c.id == SaleItem.sale_id,
                headers.c.organization_id == SaleItem.organization_id,
                headers.c.store_id == SaleItem.store_id,
            ),
        )
        .join(
            StoreProduct,
            listing_join(SaleItem.organization_id, SaleItem.store_id, SaleItem.store_product_id),
        )
        .join(page, page.c.product_id == StoreProduct.product_id)
        .group_by(StoreProduct.product_id)
        .subquery()
    )
    result = list(
        db.execute(
            select(
                total.c.total,
                page.c.product_id,
                page.c.ranked_cost,
                Product.sku,
                Product.name.label("product_name"),
                Product.unit_of_measure.label("unit"),
                provenance.c.origin,
                provenance.c.ranked_subtotal,
                provenance.c.record_count,
                provenance.c.waste_quantity,
                func.coalesce(sold.c.sold_quantity, 0).label("sold_quantity"),
            )
            .select_from(
                total.outerjoin(page, true())
                .outerjoin(
                    Product,
                    and_(
                        Product.id == page.c.product_id,
                        Product.organization_id == scope.org_id,
                    ),
                )
                .outerjoin(provenance, provenance.c.product_id == page.c.product_id)
                .outerjoin(sold, sold.c.product_id == page.c.product_id)
            )
            .order_by(page.c.ranked_cost.desc(), page.c.product_id, provenance.c.origin)
        ).mappings()
    )
    return [row for row in result if row.product_id is not None], int(result[0].total)
