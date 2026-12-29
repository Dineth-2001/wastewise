from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query

from app.api.catalogue import CatalogueRoute, ErrorResponse, unique_query
from app.api.v1.forecasts import ForecastReader, forecast_reader
from app.schemas.replenishment import RecommendationQuery, RecommendationResponse
from app.services import replenishment

router = APIRouter(
    tags=["replenishment"],
    route_class=CatalogueRoute,
    dependencies=[Depends(unique_query)],
    responses={code: {"model": ErrorResponse} for code in (401, 403, 404, 422, 500, 503)},
)


@router.get(
    "/organizations/{org_id}/stores/{store_id}/products/{store_product_id}"
    "/replenishment-recommendation",
    response_model=RecommendationResponse,
)
def get_replenishment_recommendation(
    org_id: UUID,
    store_id: UUID,
    store_product_id: UUID,
    reader: Annotated[ForecastReader, Depends(forecast_reader)],
    query: Annotated[RecommendationQuery, Query()],
) -> RecommendationResponse:
    return replenishment.recommend(
        reader.db, reader.user_id, org_id, store_id, store_product_id, reader.reference_at
    )
