from dataclasses import dataclass
from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.api.catalogue import CatalogueRoute, ErrorResponse, unique_query
from app.api.v1.auth import DB, Bearer, Config
from app.schemas import analytics as dto
from app.services import analytics, auth

router = APIRouter(
    tags=["analytics"],
    route_class=CatalogueRoute,
    dependencies=[Depends(unique_query)],
    responses={422: {"model": ErrorResponse}},
)
ORG = "/organizations/{org_id}"
STORE = ORG + "/stores/{store_id}"


@dataclass(frozen=True)
class Reader:
    db: Session
    user_id: UUID
    reference_at: datetime

    def store(
        self, org_id: UUID, store_id: UUID, query: dto.StoreQuery, maximum: int
    ) -> analytics.ReportScope:
        return analytics.store_scope(
            self.db, self.user_id, org_id, store_id, query, self.reference_at, maximum
        )


def analytics_reader(db: DB, cfg: Config, token: Bearer, response: Response) -> Reader:
    # Session.execute autobegins. SET TRANSACTION must be the first statement,
    # before obtaining the read snapshot and before authenticating.
    if db.in_transaction():
        raise RuntimeError("Analytics requires an unused request session")
    db.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
    reference_at = db.execute(select(func.clock_timestamp())).scalar_one()
    user, _ = auth.authenticated(db, cfg, token, reference_at=reference_at)
    response.headers["Cache-Control"] = "no-store"
    return Reader(db, user.id, reference_at)


Read = Annotated[Reader, Depends(analytics_reader)]


@router.get(STORE + "/analytics/overview")
def store_overview(
    org_id: UUID, store_id: UUID, reader: Read, query: Annotated[dto.OverviewQuery, Query()]
) -> dto.StoreOverview:
    report = reader.store(org_id, store_id, query, 366)
    return dto.StoreOverview(
        **analytics.overview(reader.db, report).model_dump(),
        inventory_snapshot=analytics.snapshot(reader.db, report, query.window_days),
    )


@router.get(STORE + "/analytics/daily-sales")
def store_daily_sales(
    org_id: UUID, store_id: UUID, reader: Read, query: Annotated[dto.StoreQuery, Query()]
) -> dto.DailySales:
    return analytics.daily_sales(reader.db, reader.store(org_id, store_id, query, 92))


@router.get(STORE + "/analytics/waste-trends")
def store_waste_trends(
    org_id: UUID, store_id: UUID, reader: Read, query: Annotated[dto.WasteTrendQuery, Query()]
) -> dto.WasteTrends:
    maximum = 92 if query.granularity == "day" else 366
    return analytics.waste_trends(
        reader.db, reader.store(org_id, store_id, query, maximum), query.granularity
    )


@router.get(STORE + "/analytics/waste-by-product")
def store_waste_by_product(
    org_id: UUID, store_id: UUID, reader: Read, query: Annotated[dto.WasteProductQuery, Query()]
) -> dto.WasteByProduct:
    return analytics.waste_by_product(reader.db, reader.store(org_id, store_id, query, 366), query)


@router.get(STORE + "/analytics/waste-by-reason")
def store_waste_by_reason(
    org_id: UUID, store_id: UUID, reader: Read, query: Annotated[dto.StoreQuery, Query()]
) -> dto.WasteByReason:
    return analytics.waste_by_reason(reader.db, reader.store(org_id, store_id, query, 366))


@router.get(ORG + "/analytics/overview")
def organization_overview(
    org_id: UUID, reader: Read, query: Annotated[dto.OrganizationQuery, Query()]
) -> dto.OrganizationOverview:
    return analytics.overview(
        reader.db,
        analytics.organization_scope(reader.db, reader.user_id, org_id, query, reader.reference_at),
    )
