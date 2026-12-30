"""Versioned API routes."""

from fastapi import APIRouter

from app.api.v1.analytics import router as analytics_router
from app.api.v1.auth import router as auth_router
from app.api.v1.browser_auth import router as browser_auth_router
from app.api.v1.catalogue import router as catalogue_router
from app.api.v1.discount_recommendation import router as discount_recommendation_router
from app.api.v1.forecasts import router as forecasts_router
from app.api.v1.inventory import mutations as inventory_mutations
from app.api.v1.inventory import receiving as receiving_router
from app.api.v1.inventory import router as inventory_router
from app.api.v1.organizations import router as organizations_router
from app.api.v1.procurement import router as procurement_router
from app.api.v1.replenishment import router as replenishment_router
from app.api.v1.sales import router as sales_router
from app.api.v1.sales import writes as sales_writes
from app.api.v1.waste import router as waste_router
from app.api.v1.waste import writes as waste_writes
from app.api.v1.waste_projection import router as waste_projection_router

router = APIRouter(prefix="/api/v1")
router.include_router(auth_router)
router.include_router(browser_auth_router)
router.include_router(organizations_router)
router.include_router(catalogue_router)
router.include_router(procurement_router)
router.include_router(inventory_router)
router.include_router(receiving_router)
router.include_router(inventory_mutations)
router.include_router(sales_router)
router.include_router(sales_writes)
router.include_router(waste_router)
router.include_router(waste_writes)
router.include_router(analytics_router)
router.include_router(forecasts_router)
router.include_router(waste_projection_router)
router.include_router(replenishment_router)
router.include_router(discount_recommendation_router)
