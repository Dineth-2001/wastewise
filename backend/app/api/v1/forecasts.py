from dataclasses import dataclass
from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.api.catalogue import CatalogueRoute, ErrorResponse, unique_query
from app.api.v1.auth import DB, Bearer, Config
from app.schemas.forecasts import ForecastQuery, ForecastResponse
from app.services import auth, forecasts

router = APIRouter(
    tags=["forecasts"],
    route_class=CatalogueRoute,
    dependencies=[Depends(unique_query)],
    responses={code: {"model": ErrorResponse} for code in (401, 403, 404, 422, 500, 503)},
)


@dataclass(frozen=True)
class ForecastReader:
    db: Session
    user_id: UUID
    reference_at: datetime


def forecast_reader(db: DB, cfg: Config, token: Bearer, response: Response) -> ForecastReader:
    if db.in_transaction():
        raise RuntimeError("Forecasting requires an unused request session")
    db.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
    reference_at = db.execute(select(func.clock_timestamp())).scalar_one()
    user, _ = auth.authenticated(db, cfg, token, reference_at=reference_at)
    response.headers["Cache-Control"] = "no-store"
    return ForecastReader(db, user.id, reference_at)


@router.get(
    "/organizations/{org_id}/stores/{store_id}/products/{store_product_id}/forecast",
    response_model=ForecastResponse,
)
def get_forecast(
    org_id: UUID,
    store_id: UUID,
    store_product_id: UUID,
    reader: Annotated[ForecastReader, Depends(forecast_reader)],
    query: Annotated[ForecastQuery, Query()],
) -> ForecastResponse:
    return forecasts.forecast(
        reader.db,
        reader.user_id,
        org_id,
        store_id,
        store_product_id,
        reader.reference_at,
        query.horizon,
    )
