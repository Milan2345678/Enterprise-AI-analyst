"""Response contracts for dashboard aggregates."""

from pydantic import BaseModel


class KpiResponse(BaseModel):
    revenue: float
    orders: int
    roas: float
    spend: float
    data_mode: str
    period_start: str
    period_end: str


class RevenuePoint(BaseModel):
    date: str
    revenue: float
    orders: int


class ProductPerformance(BaseModel):
    name: str
    category: str
    revenue: float
    units: int


class CampaignPerformance(BaseModel):
    id: int
    name: str
    channel: str
    spend: float
    sales: float
    roas: float
    clicks: int
    impressions: int
    keywords: list[str]
    bid_amount: float
