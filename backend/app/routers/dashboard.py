"""Dashboard data endpoints."""

from fastapi import APIRouter, Depends, Query
from sqlalchemy.engine import Connection

from app.db.connection import get_connection
from app.schemas.analytics import (
    CampaignPerformance,
    KpiResponse,
    ProductPerformance,
    RevenuePoint,
)
from app.services.cache import cached_value
from app.services.analytics import get_campaigns, get_kpis, get_revenue, get_top_products

router = APIRouter(prefix="/api", tags=["dashboard"])


@router.get("/kpis", response_model=KpiResponse)
def kpis(
    days: int = Query(default=30, ge=1, le=365),
    connection: Connection = Depends(get_connection),
) -> dict:
    """Get core retail and campaign metrics."""
    return cached_value(
        f"dashboard:kpis:{days}",
        lambda: get_kpis(connection, days),
    )


@router.get("/revenue", response_model=list[RevenuePoint])
def revenue(
    days: int = Query(default=30, ge=1, le=365),
    connection: Connection = Depends(get_connection),
) -> list[dict]:
    """Get the revenue series for the selected period."""
    return cached_value(
        f"dashboard:revenue:{days}",
        lambda: get_revenue(connection, days),
    )


@router.get("/top-products", response_model=list[ProductPerformance])
def top_products(
    days: int = Query(default=30, ge=1, le=365),
    connection: Connection = Depends(get_connection),
) -> list[dict]:
    """Get the highest-revenue products for the selected period."""
    return cached_value(
        f"dashboard:products:{days}",
        lambda: get_top_products(connection, days),
    )


@router.get("/campaigns", response_model=list[CampaignPerformance])
def campaigns(
    days: int = Query(default=30, ge=1, le=365),
    connection: Connection = Depends(get_connection),
) -> list[dict]:
    """Get campaign performance and current targeting settings."""
    return cached_value(
        f"dashboard:campaigns:{days}",
        lambda: get_campaigns(connection, days),
    )
