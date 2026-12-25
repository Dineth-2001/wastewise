from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal, localcontext
from typing import cast
from uuid import UUID

from sqlalchemy.engine import RowMapping
from sqlalchemy.orm import Session

from app.repositories import analytics as repo
from app.repositories import inventory_reports, organizations
from app.schemas import analytics as dto
from app.schemas.waste import WasteReason
from app.services.catalogue_access import CatalogueError, scope

REASONS: tuple[WasteReason, ...] = ("expired", "spoiled", "damaged", "quality_issue", "other")
ZERO = Decimal(0)


@dataclass(frozen=True)
class ReportScope:
    events: repo.EventScope
    today: date
    active_store: bool = False

    def metadata(self) -> dto.Report:
        return dto.Report(
            reference_at=self.events.reference_at,
            period=dto.Period(
                start_date=self.events.start,
                end_date=self.events.end,
                timezone=self.events.timezone,
                includes_partial_day=self.events.end > self.today,
            ),
        )


def reporting_dates(query: dto.PeriodQuery, today: date, maximum: int) -> tuple[date, date]:
    start = query.start_date or today - timedelta(days=30)
    end = query.end_date or today
    if (
        start <= date.min
        or end > today + timedelta(days=1)
        or not 0 < (end - start).days <= maximum
    ):
        raise CatalogueError(422, "invalid_request", "Invalid reporting period")
    return start, end


def store_scope(
    db: Session,
    user_id: UUID,
    org_id: UUID,
    store_id: UUID,
    query: dto.StoreQuery,
    reference_at: datetime,
    maximum: int,
) -> ReportScope:
    access = scope(db, user_id, org_id, store_id)
    if query.include_inactive_store:
        access.require_org("org.manage")
    store = access.visible_store(
        organizations.store(db, org_id, store_id), inspect=query.include_inactive_store
    )
    access.require_store("store.analytics.read")
    today = repo.local_date(db, reference_at, store.timezone)
    start, end = reporting_dates(query, today, maximum)
    return ReportScope(
        repo.EventScope(
            org_id, store_id, query.include_inactive_store, store.timezone, start, end, reference_at
        ),
        today,
        store.is_active,
    )


def organization_scope(
    db: Session, user_id: UUID, org_id: UUID, query: dto.OrganizationQuery, reference_at: datetime
) -> ReportScope:
    access = scope(db, user_id, org_id)
    access.require_org("org.analytics.read")
    if query.include_inactive_stores:
        access.require_org("org.manage")
    today = repo.local_date(db, reference_at, "UTC")
    start, end = reporting_dates(query, today, 92)
    return ReportScope(
        repo.EventScope(
            org_id, None, query.include_inactive_stores, "UTC", start, end, reference_at
        ),
        today,
    )


def buckets(report: ReportScope, granularity: dto.Granularity) -> list[tuple[date, dto.Bucket]]:
    start, end = report.events.start, report.events.end
    weekly = granularity == "week"
    current = start - timedelta(days=start.weekday()) if weekly else start
    step = timedelta(days=7 if weekly else 1)
    output = []
    while current < end:
        following = current + step
        clipped_start, clipped_end = max(current, start), min(following, end)
        output.append(
            (
                current,
                dto.Bucket(
                    start_date=clipped_start,
                    end_date=clipped_end,
                    is_partial=clipped_start != current
                    or clipped_end != following
                    or clipped_end > report.today,
                ),
            )
        )
        current = following
    return output


def group_rows(rows: list[RowMapping], key: str) -> dict[object, list[RowMapping]]:
    grouped: dict[object, list[RowMapping]] = defaultdict(list)
    for row in rows:
        grouped[row[key]].append(row)
    return grouped


def percentage(numerator: Decimal, denominator: Decimal) -> Decimal | None:
    return 100 * numerator / denominator if denominator else None


def currency_costs(costs: dict[str, dict[str, Decimal]]) -> list[dto.CurrencyCost]:
    return [
        dto.CurrencyCost(
            acquisition_currency_code=currency,
            amount=sum(origins.values(), ZERO),
            by_provenance=[
                dto.OriginCost(acquisition_cost_origin=cast(dto.Origin, origin), amount=amount)
                for origin, amount in sorted(origins.items())
            ],
            has_estimated_acquisition_cost="estimated" in origins,
        )
        for currency, origins in sorted(costs.items())
    ]


def unit_quantities(units: dict[str, Decimal]) -> list[dto.UnitQuantity]:
    return [
        dto.UnitQuantity(unit=unit, quantity=quantity) for unit, quantity in sorted(units.items())
    ]


def sales_metrics(
    totals: list[RowMapping], costs: list[RowMapping], units: list[RowMapping]
) -> dto.SalesMetrics:
    with localcontext() as context:
        # Source products have scale <= 7 and at most 21 integral digits.
        # PostgreSQL counts are int64. Keep ample precision for sums and ratios.
        context.prec = 100
        by_selling: dict[str, dict[str, dict[str, Decimal]]] = defaultdict(
            lambda: defaultdict(dict)
        )
        for row in costs:
            by_selling[row.currency_code][row.currency][row.origin] = row.cost
        metrics = []
        for row in sorted(totals, key=lambda item: item.currency_code):
            acquisition = currency_costs(by_selling[row.currency_code])
            status: dto.CostStatus = "compatible"
            if row.incomplete or not acquisition:
                status = "incomplete"
            elif by_selling[row.currency_code].keys() != {row.currency_code}:
                status = "incompatible"
            profit = row.revenue - acquisition[0].amount if status == "compatible" else None
            discount = row.list_value - row.revenue
            metrics.append(
                dto.SellingCurrency(
                    selling_currency_code=row.currency_code,
                    transaction_count=row.transaction_count,
                    discounted_transaction_count=row.discounted,
                    revenue=row.revenue,
                    list_price_value=row.list_value,
                    discount_amount=discount,
                    discount_rate_percent=percentage(discount, row.list_value),
                    average_transaction_value=row.revenue / row.transaction_count,
                    cogs_by_currency=acquisition,
                    gross_profit=profit,
                    gross_profit_margin_percent=percentage(profit, row.revenue)
                    if profit is not None
                    else None,
                    cost_currency_status=status,
                    has_estimated_acquisition_cost=any(
                        cost.has_estimated_acquisition_cost for cost in acquisition
                    ),
                )
            )
        return dto.SalesMetrics(
            transaction_count=sum(group.transaction_count for group in metrics),
            discounted_transaction_count=sum(
                group.discounted_transaction_count for group in metrics
            ),
            quantity_sold_by_unit=unit_quantities({row.unit: row.quantity for row in units}),
            by_selling_currency=metrics,
        )


def waste_metrics(rows: list[RowMapping]) -> dto.WasteMetrics:
    with localcontext() as context:
        context.prec = 100
        units: dict[str, Decimal] = defaultdict(Decimal)
        costs: dict[str, dict[str, Decimal]] = defaultdict(lambda: defaultdict(Decimal))
        for row in rows:
            units[row.unit] += row.quantity
            costs[row.currency][row.origin] += row.cost
        return dto.WasteMetrics(
            waste_record_count=sum(row.record_count for row in rows),
            waste_quantity_by_unit=unit_quantities(units),
            waste_acquisition_cost_by_currency=currency_costs(costs),
        )


def snapshot(db: Session, report: ReportScope, window_days: int) -> dto.InventorySnapshot | None:
    events = report.events
    if not report.active_store or events.store_id is None:
        return None
    rows, counts = inventory_reports.store_snapshot(
        db, events.org_id, events.store_id, report.today, window_days
    )
    with localcontext() as context:
        context.prec = 100
        values = [
            dto.StockCurrency.model_validate(
                {
                    "acquisition_currency_code": currency,
                    "by_provenance": [
                        dto.StockOrigin.model_validate(
                            dict(row, acquisition_cost_origin=row.origin)
                        )
                        for row in sorted(group, key=lambda item: item.origin)
                    ],
                    "has_estimated_acquisition_cost": any(
                        row.origin == "estimated" for row in group
                    ),
                    **{
                        field: sum((row[field] for row in group), ZERO)
                        for field in dto.StockValues.model_fields
                    },
                }
            )
            for currency, group in sorted(
                group_rows(rows, "currency").items(), key=lambda entry: str(entry[0])
            )
        ]
    return dto.InventorySnapshot(
        reference_at=events.reference_at,
        local_date=report.today,
        window_days=window_days,
        positive_stock_batch_count=sum(row.positive_stock_batch_count for row in rows),
        expired_batch_count=sum(row.expired_batch_count for row in rows),
        near_expiry_batch_count=sum(row.near_expiry_batch_count for row in rows),
        out_of_stock_listing_count=counts.out_of_stock_listing_count,
        low_stock_listing_count=counts.low_stock_listing_count,
        acquisition_value_by_currency=values,
    )


def overview(db: Session, report: ReportScope) -> dto.OrganizationOverview:
    return dto.OrganizationOverview(
        **report.metadata().model_dump(),
        sales=sales_metrics(*repo.sales_metrics(db, report.events, None)),
        waste=waste_metrics(repo.waste_metrics(db, report.events)),
    )


def daily_sales(db: Session, report: ReportScope) -> dto.DailySales:
    totals, costs, units = repo.sales_metrics(db, report.events, "day")
    total_groups, cost_groups, unit_groups = (
        group_rows(rows, "bucket") for rows in (totals, costs, units)
    )
    return dto.DailySales(
        **report.metadata().model_dump(),
        buckets=[
            dto.SalesBucket(
                **bucket.model_dump(),
                **sales_metrics(
                    total_groups.get(key, []), cost_groups.get(key, []), unit_groups.get(key, [])
                ).model_dump(),
            )
            for key, bucket in buckets(report, "day")
        ],
    )


def waste_trends(db: Session, report: ReportScope, granularity: dto.Granularity) -> dto.WasteTrends:
    groups = group_rows(repo.waste_metrics(db, report.events, granularity), "bucket")
    return dto.WasteTrends(
        **report.metadata().model_dump(),
        granularity=granularity,
        buckets=[
            dto.WasteBucket(
                **bucket.model_dump(), **waste_metrics(groups.get(key, [])).model_dump()
            )
            for key, bucket in buckets(report, granularity)
        ],
    )


def waste_by_reason(db: Session, report: ReportScope) -> dto.WasteByReason:
    by_reason = group_rows(repo.waste_metrics(db, report.events, by_reason=True), "bucket")
    return dto.WasteByReason(
        **report.metadata().model_dump(),
        items=[
            dto.WasteReasonRow(
                reason=reason, **waste_metrics(by_reason.get(reason, [])).model_dump()
            )
            for reason in REASONS
        ],
    )


def waste_by_product(
    db: Session, report: ReportScope, query: dto.WasteProductQuery
) -> dto.WasteByProduct:
    currency = query.acquisition_currency_code
    rows, total = repo.waste_ranking(db, report.events, currency, query.limit, query.offset)
    items = []
    with localcontext() as context:
        context.prec = 100
        for product_id, group in group_rows(rows, "product_id").items():
            row = group[0]
            wasted = sum((part.waste_quantity for part in group), ZERO)
            origins = {
                part.origin: part.ranked_subtotal
                for part in group
                if part.ranked_subtotal is not None
            }
            items.append(
                dto.WasteProduct(
                    product_id=cast(UUID, product_id),
                    sku=row.sku,
                    product_name=row.product_name,
                    unit=row.unit,
                    waste_record_count_all_currencies=sum(part.record_count for part in group),
                    waste_quantity_all_currencies=wasted,
                    sold_quantity_all_currencies=row.sold_quantity,
                    acquisition_currency_code=currency,
                    ranked_currency_waste_cost=row.ranked_cost,
                    by_provenance=currency_costs({currency: origins})[0].by_provenance,
                    has_estimated_acquisition_cost="estimated" in origins,
                    recorded_waste_outflow_share_percent=percentage(
                        wasted, row.sold_quantity + wasted
                    ),
                )
            )
    return dto.WasteByProduct(
        **report.metadata().model_dump(),
        items=items,
        total=total,
        limit=query.limit,
        offset=query.offset,
    )
