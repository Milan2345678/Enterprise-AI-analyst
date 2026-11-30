"""Typed, allowlisted analytics operations over the read-only query layer."""

from dataclasses import dataclass
from datetime import date
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy.engine import Connection

from app.db.queries import execute_read_query
from app.schemas.chat import QueryPlan
from app.services.query_plan import METRIC_REGISTRY


class BoundedDateRange(BaseModel):
    """Shared bounded date interval for registered tool inputs."""

    model_config = ConfigDict(extra="forbid")

    start_date: date
    end_date: date

    @model_validator(mode="after")
    def validate_range(self) -> "BoundedDateRange":
        span = (self.end_date - self.start_date).days
        if span < 1 or span > 3660:
            raise ValueError("The date range must be between 1 and 3660 days.")
        return self


class SalesArgs(BoundedDateRange):
    pass


class ProductPerformanceArgs(BoundedDateRange):
    dimension: Literal["product", "category"] = "product"
    metric: Literal["revenue", "orders", "units", "aov"] = "revenue"
    direction: Literal["asc", "desc"] = "desc"
    limit: int = Field(default=10, ge=1, le=50)


class CampaignPerformanceArgs(BoundedDateRange):
    metric: Literal["revenue", "spend", "clicks", "impressions", "roas"] = "revenue"
    direction: Literal["asc", "desc"] = "desc"
    limit: int = Field(default=100, ge=1, le=100)
    campaign_name: str | None = Field(default=None, max_length=200)


class CompareCampaignsArgs(BoundedDateRange):
    campaign_ids: list[int] = Field(min_length=2, max_length=10)
    metric: Literal["revenue", "spend", "clicks", "impressions", "roas"] = "revenue"
    direction: Literal["asc", "desc"] = "desc"

    @model_validator(mode="after")
    def require_distinct_campaigns(self) -> "CompareCampaignsArgs":
        if any(campaign_id < 1 for campaign_id in self.campaign_ids):
            raise ValueError("Campaign identifiers must be positive.")
        if len(set(self.campaign_ids)) != len(self.campaign_ids):
            raise ValueError("Campaign identifiers must be distinct.")
        return self


class RoasTrendArgs(BoundedDateRange):
    granularity: Literal["day", "week"] = "day"
    limit: int = Field(default=90, ge=1, le=365)


@dataclass(frozen=True)
class ToolQuery:
    """Validated tool input compiled to a static query and bound parameters."""

    name: str
    sql: str
    parameters: dict[str, Any]


_ARGUMENT_MODELS: dict[str, type[BaseModel]] = {
    "get_sales": SalesArgs,
    "get_product_performance": ProductPerformanceArgs,
    "get_campaign_performance": CampaignPerformanceArgs,
    "compare_campaigns": CompareCampaignsArgs,
    "get_roas_trend": RoasTrendArgs,
}


def _date_parameters(args: BoundedDateRange) -> dict[str, Any]:
    return {"start_date": args.start_date, "end_date": args.end_date}


def build_tool_query(name: str, arguments: dict[str, Any]) -> ToolQuery:
    """Validate an allowlisted operation and compile only static SQL fragments."""
    model = _ARGUMENT_MODELS.get(name)
    if model is None:
        raise ValueError("The requested analytics tool is not available.")
    args = model.model_validate(arguments)
    parameters = _date_parameters(args)

    if isinstance(args, SalesArgs):
        sql = (
            "SELECT COALESCE(SUM(total_amount), 0) AS revenue, COUNT(*) AS orders "
            "FROM orders WHERE status = 'completed' "
            "AND ordered_at >= :start_date AND ordered_at < :end_date"
        )
    elif isinstance(args, ProductPerformanceArgs):
        dimension = args.dimension
        group_column = "p.name" if dimension == "product" else "p.category"
        if dimension == "product":
            entity_columns = "p.id AS id, p.name AS name, p.category AS category"
            group_by = "p.id, p.name, p.category"
        else:
            entity_columns = "p.category AS category"
            group_by = "p.category"
        projections = ", ".join(
            f"{definition.order_item_expression} AS {metric}"
            for metric, definition in METRIC_REGISTRY.items()
            if definition.order_item_expression is not None
        )
        order_expression = METRIC_REGISTRY[args.metric].order_expression
        sql = (
            f"SELECT {entity_columns}, {projections} "
            "FROM order_items AS oi JOIN orders AS o ON oi.order_id = o.id "
            "JOIN products AS p ON p.id = oi.product_id "
            "WHERE o.status = 'completed' AND o.ordered_at >= :start_date "
            "AND o.ordered_at < :end_date "
            f"GROUP BY {group_by} "
            f"ORDER BY {order_expression} {args.direction.upper()}, {group_column} ASC "
            "LIMIT :limit"
        )
        parameters["limit"] = args.limit
    elif isinstance(args, CampaignPerformanceArgs):
        order_expression = METRIC_REGISTRY[args.metric].order_expression
        campaign_filter = "AND c.name = :campaign_name " if args.campaign_name else ""
        sql = (
            "SELECT c.id AS id, c.name AS name, c.channel AS channel, "
            "SUM(m.sales) AS revenue, SUM(m.sales) AS sales, SUM(m.spend) AS spend, "
            "SUM(m.clicks) AS clicks, SUM(m.impressions) AS impressions, "
            "SUM(m.sales) / NULLIF(SUM(m.spend), 0) AS roas "
            "FROM campaigns AS c JOIN daily_campaign_metrics AS m ON m.campaign_id = c.id "
            "WHERE m.metric_date >= :start_date AND m.metric_date < :end_date "
            f"{campaign_filter}"
            "GROUP BY c.id, c.name, c.channel "
            f"ORDER BY {order_expression} {args.direction.upper()}, c.name ASC LIMIT :limit"
        )
        parameters["limit"] = args.limit
        if args.campaign_name:
            parameters["campaign_name"] = args.campaign_name
    elif isinstance(args, CompareCampaignsArgs):
        order_expression = METRIC_REGISTRY[args.metric].order_expression
        names = [f"campaign_id_{index}" for index in range(len(args.campaign_ids))]
        parameters.update(dict(zip(names, args.campaign_ids, strict=True)))
        placeholders = ", ".join(f":{key}" for key in names)
        sql = (
            "SELECT c.id AS id, c.name AS name, SUM(m.sales) AS revenue, "
            "SUM(m.spend) AS spend, SUM(m.clicks) AS clicks, "
            "SUM(m.impressions) AS impressions, "
            "SUM(m.sales) / NULLIF(SUM(m.spend), 0) AS roas "
            "FROM campaigns AS c JOIN daily_campaign_metrics AS m ON m.campaign_id = c.id "
            f"WHERE c.id IN ({placeholders}) AND m.metric_date >= :start_date "
            "AND m.metric_date < :end_date "
            "GROUP BY c.id, c.name "
            f"ORDER BY {order_expression} {args.direction.upper()}, c.name ASC LIMIT 50"
        )
    else:
        assert isinstance(args, RoasTrendArgs)
        sql = (
            "SELECT date_trunc(:granularity, m.metric_date)::date AS date, "
            "SUM(m.sales) / NULLIF(SUM(m.spend), 0) AS roas "
            "FROM daily_campaign_metrics AS m "
            "WHERE m.metric_date >= :start_date AND m.metric_date < :end_date "
            "GROUP BY date_trunc(:granularity, m.metric_date)::date "
            "ORDER BY date ASC LIMIT :limit"
        )
        parameters.update({"granularity": args.granularity, "limit": args.limit})
    return ToolQuery(name=name, sql=sql, parameters=parameters)


def execute_analytics_tool(
    connection: Connection,
    name: str,
    arguments: dict[str, Any],
) -> tuple[str, list[dict[str, Any]], bool]:
    """Validate, compile, and run a registered tool via the shared read-only executor."""
    query = build_tool_query(name, arguments)
    safe_sql, rows, truncated = execute_read_query(
        connection,
        query.sql,
        query.parameters,
    )
    return safe_sql, rows, truncated


def select_plan_tool(plan: QueryPlan) -> tuple[str, dict[str, Any]] | None:
    """Choose one safe tool for common plan shapes; other requests use text-to-SQL."""
    if not plan.time_window or not plan.metric:
        return None
    dates = {
        "start_date": plan.time_window.start_date,
        "end_date": plan.time_window.end_date,
    }
    if (
        plan.intent == "ranking"
        and plan.dimension in ("product", "category")
        and not plan.include_zero_sales
        and plan.metric in {
        "revenue", "orders", "units", "aov",
        }
    ):
        return "get_product_performance", {
            **dates,
            "dimension": plan.dimension,
            "metric": plan.metric,
            "direction": plan.direction,
            "limit": plan.limit,
        }
    if plan.intent == "ranking" and plan.dimension == "campaign" and plan.metric in {
        "revenue", "spend", "clicks", "impressions", "roas",
    }:
        return "get_campaign_performance", {
            **dates,
            "metric": plan.metric,
            "direction": plan.direction,
            "limit": plan.limit,
        }
    if plan.intent == "trend" and plan.dimension == "date" and plan.metric == "roas":
        days = (plan.time_window.end_date - plan.time_window.start_date).days
        return "get_roas_trend", {
            **dates,
            "granularity": "day",
            "limit": min(max(days, 1), 365),
        }
    if plan.intent == "aggregate" and plan.dimension == "none" and plan.metric in {
        "revenue", "orders",
    }:
        return "get_sales", dates
    return None
