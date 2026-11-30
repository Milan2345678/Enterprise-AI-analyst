"""Validated query plans, deterministic question parsing, and plan-driven SQL."""

import re
from datetime import date, timedelta
from typing import Any, Literal

from pydantic import BaseModel
from sqlglot import exp, parse_one
from sqlglot.errors import ParseError

from app.schemas.chat import QueryPlan, TimeWindow

MAX_PLAN_LIMIT = 50
Intent = Literal[
    "ranking", "aggregate", "trend", "comparison",
    "explain_change", "unsupported", "needs_clarification",
]
SCHEMA_DESCRIPTION = """
PostgreSQL tables:
- products(id, sku, name, category, price, created_at)
- customers(id, segment, region, created_at)
- orders(id, customer_id, ordered_at, status, channel, total_amount)
- order_items(id, order_id, product_id, quantity, unit_price, line_total)
- campaigns(id, name, channel, platform, objective, keywords, bid_amount, is_active)
- daily_campaign_metrics(id, campaign_id, metric_date, spend, impressions, clicks, sales, roas)
- campaign_change_log(id, campaign_id, changed_at, setting, previous_value, new_value)
Join order_items.order_id to orders.id and order_items.product_id to products.id.
Join daily_campaign_metrics.campaign_id to campaigns.id. Exclude refunded orders from sales.
"""


class MetricDefinition(BaseModel):
    """Canonical calculation, source, join, filter, and formatting for a metric."""

    label: str
    format: Literal["currency", "count", "ratio"]
    order_expression: str
    family: Literal["orders", "campaigns"]
    order_item_expression: str | None = None
    order_total_expression: str | None = None
    campaign_expression: str | None = None
    order_tables: tuple[str, ...] = ("orders",)
    order_joins: tuple[str, ...] = ()
    order_customer_join: str = "c.id = o.customer_id"
    order_date_column: str = "o.ordered_at"
    order_filter: str = "o.status = 'completed'"
    campaign_tables: tuple[str, ...] = ("daily_campaign_metrics",)
    campaign_joins: tuple[str, ...] = ()
    campaign_date_column: str = "m.metric_date"


METRIC_REGISTRY: dict[str, MetricDefinition] = {
    "revenue": MetricDefinition(
        label="revenue", format="currency", order_expression="revenue", family="orders",
        order_item_expression="SUM(oi.line_total)", order_total_expression="SUM(o.total_amount)",
        campaign_expression="SUM(m.sales)", order_tables=("orders", "order_items", "products"),
        order_joins=("oi.order_id = o.id", "p.id = oi.product_id"),
        campaign_tables=("campaigns", "daily_campaign_metrics"),
        campaign_joins=("m.campaign_id = c.id",),
    ),
    "orders": MetricDefinition(
        label="orders", format="count", order_expression="orders", family="orders",
        order_item_expression="COUNT(DISTINCT o.id)", order_total_expression="COUNT(DISTINCT o.id)",
        order_tables=("orders", "order_items", "products"),
        order_joins=("oi.order_id = o.id", "p.id = oi.product_id"),
    ),
    "units": MetricDefinition(
        label="units sold", format="count", order_expression="units", family="orders",
        order_item_expression="SUM(oi.quantity)", order_total_expression="COALESCE(SUM(i.units), 0)",
        order_tables=("orders", "order_items", "products"),
        order_joins=("oi.order_id = o.id", "p.id = oi.product_id"),
    ),
    "spend": MetricDefinition(
        label="spend", format="currency", order_expression="spend", family="campaigns",
        campaign_expression="SUM(m.spend)", campaign_tables=("campaigns", "daily_campaign_metrics"),
        campaign_joins=("m.campaign_id = c.id",),
    ),
    "clicks": MetricDefinition(
        label="clicks", format="count", order_expression="clicks", family="campaigns",
        campaign_expression="SUM(m.clicks)", campaign_tables=("campaigns", "daily_campaign_metrics"),
        campaign_joins=("m.campaign_id = c.id",),
    ),
    "impressions": MetricDefinition(
        label="impressions", format="count", order_expression="impressions", family="campaigns",
        campaign_expression="SUM(m.impressions)", campaign_tables=("campaigns", "daily_campaign_metrics"),
        campaign_joins=("m.campaign_id = c.id",),
    ),
    "roas": MetricDefinition(
        label="ROAS", format="ratio", order_expression="roas", family="campaigns",
        campaign_expression="SUM(m.sales) / NULLIF(SUM(m.spend), 0)",
        campaign_tables=("campaigns", "daily_campaign_metrics"),
        campaign_joins=("m.campaign_id = c.id",),
    ),
    "aov": MetricDefinition(
        label="average order value", format="currency", order_expression="aov", family="orders",
        order_item_expression="SUM(oi.line_total) / NULLIF(COUNT(DISTINCT o.id), 0)",
        order_total_expression="SUM(o.total_amount) / NULLIF(COUNT(DISTINCT o.id), 0)",
        order_tables=("orders", "order_items", "products"),
        order_joins=("oi.order_id = o.id", "p.id = oi.product_id"),
    ),
}

DIRECTION_TERMS: dict[str, Literal["desc", "asc"]] = {
    "highest": "desc", "top": "desc", "best": "desc", "most": "desc",
    "largest": "desc", "greatest": "desc", "leading": "desc",
    "lowest": "asc", "bottom": "asc", "worst": "asc", "least": "asc",
    "smallest": "asc", "fewest": "asc",
}

METRIC_TERMS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("roas", ("roas", "return on ad spend")),
    ("impressions", ("impressions",)),
    ("clicks", ("clicks", "click")),
    ("spend", ("spend", "ad spend", "cost")),
    ("units", ("units sold", "unit sold", "units", "quantity")),
    ("orders", ("orders", "order count")),
    ("aov", ("average order value", "aov")),
    ("revenue", ("revenue", "sales", "sale")),
)

DIMENSION_TERMS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("category", ("categories", "category", "product line")),
    ("product", ("products", "product", "sku", "items", "item")),
    ("campaign", ("campaigns", "campaign")),
    ("customer", ("customers", "customer", "segments", "segment")),
    ("date", ("daily", "by day", "by date", "each day", "per day", "series", "over time", "trend", "weekly", "monthly")),
)


def _contains_term(text: str, terms: tuple[str, ...] | list[str]) -> bool:
    return any(re.search(rf"(?<!\w){re.escape(term)}(?!\w)", text) for term in terms)


def _resolve_window(question: str, today: date | None = None) -> TimeWindow:
    current = today or date.today()
    lowered = question.lower()
    last_days = re.search(r"\blast\s+(\d{1,3})\s+days?\b", lowered)
    if last_days:
        days = max(1, min(int(last_days.group(1)), 3660))
        return TimeWindow(
            label=f"last {days} days",
            start_date=current - timedelta(days=days - 1),
            end_date=current + timedelta(days=1),
        )
    if re.search(r"\bthis month\b|\bmonth to date\b", lowered):
        start = current.replace(day=1)
        return TimeWindow(label="this month", start_date=start, end_date=current + timedelta(days=1))
    if re.search(r"\blast month\b", lowered):
        end = current.replace(day=1)
        start = (end - timedelta(days=1)).replace(day=1)
        return TimeWindow(label="last month", start_date=start, end_date=end)
    if re.search(r"\bthis week\b|\bweek to date\b", lowered):
        start = current - timedelta(days=current.weekday())
        return TimeWindow(label="this week", start_date=start, end_date=current + timedelta(days=1))
    if re.search(r"\blast week\b", lowered):
        end = current - timedelta(days=current.weekday())
        return TimeWindow(label="last week", start_date=end - timedelta(days=7), end_date=end)
    if re.search(r"\bytd\b|year to date", lowered):
        start = current.replace(month=1, day=1)
        return TimeWindow(label="year to date", start_date=start, end_date=current + timedelta(days=1))
    explicit = re.search(
        r"\b(?:from|between)\s+(\d{4}-\d{2}-\d{2})\s+(?:to|and)\s+(\d{4}-\d{2}-\d{2})\b",
        lowered,
    )
    if explicit:
        start, end = date.fromisoformat(explicit.group(1)), date.fromisoformat(explicit.group(2))
        return TimeWindow(
            label=f"{start.isoformat()} to {end.isoformat()}",
            start_date=start,
            end_date=end + timedelta(days=1),
            source="explicit",
        )
    return TimeWindow(
        label="last 30 days",
        start_date=current - timedelta(days=29),
        end_date=current + timedelta(days=1),
    )


def parse_question(question: str, today: date | None = None) -> QueryPlan:
    """Deterministically interpret common retail analytics questions in mock mode."""
    lowered = question.lower().strip()
    if not lowered or re.search(
        r"^\s*(delete|drop|truncate|update|insert|alter)\b|\bgive me your database\b",
        lowered,
    ):
        return QueryPlan(
            intent="unsupported",
            notes=["I can answer read-only questions about retail sales, products, customers, and campaigns."],
        )

    direction = next(
        (value for term, value in DIRECTION_TERMS.items() if _contains_term(lowered, (term,))),
        "desc",
    )
    metric = next(
        (name for name, terms in METRIC_TERMS if _contains_term(lowered, terms)),
        None,
    )
    dimension = next(
        (name for name, terms in DIMENSION_TERMS if _contains_term(lowered, terms)),
        None,
    )
    limit_match = re.search(r"\b(?:top|bottom|first)\s+(\d{1,3})\b", lowered)
    limit = max(1, min(int(limit_match.group(1)), MAX_PLAN_LIMIT)) if limit_match else 10
    include_zero = bool(re.search(r"\b(?:including|include|with)\s+(?:items?\s+)?(?:with\s+)?zero\s+sales\b", lowered))
    business_terms = (
        "revenue", "sales", "sale", "orders", "order", "product", "sku", "item",
        "category", "campaign", "roas", "spend", "click", "impression", "customer",
        "units", "unit", "trend", "performance", "business", "retail", "aov",
        "trading", "summary", "snapshot", "store", "headline", "overall",
    )
    is_explain = _contains_term(
        lowered,
        (
            "why", "explain", "drop", "dropped", "declined", "change", "changed",
            "changes", "movement", "worse", "underperform",
        ),
    )
    if (
        metric is None
        and dimension is None
        and not _contains_term(lowered, business_terms)
        and not is_explain
    ):
        return QueryPlan(intent="unsupported", notes=["The question is outside the available retail analytics data."])

    if is_explain and metric is None:
        metric = "roas"
    if dimension is None:
        dimension = (
            "campaign"
            if is_explain and metric in ("spend", "clicks", "impressions", "roas")
            else "none"
        )
    is_comparison = _contains_term(lowered, ("compare", "versus", "vs", "compared"))
    is_trend = dimension == "date" or _contains_term(lowered, ("trend", "over time"))
    is_ranking = direction != "desc" or _contains_term(lowered, ("top", "best", "leading", "rank", "highest", "most"))
    if is_explain:
        intent: Intent = "explain_change"
    elif is_comparison:
        intent = "comparison"
    elif is_trend:
        intent = "trend"
    elif is_ranking or (dimension in ("product", "category", "campaign", "customer") and metric):
        intent = "ranking"
    else:
        intent = "aggregate"

    if metric is None:
        metric = "revenue"
    window = _resolve_window(question, today)
    if intent == "ranking" and dimension == "none":
        return QueryPlan(
            intent="needs_clarification",
            metric=metric,
            dimension=dimension,
            direction=direction,
            limit=limit,
            time_window=window,
            notes=["Which entity should be ranked: products, categories, campaigns, or customers?"],
        )
    campaign_only = ("spend", "clicks", "impressions", "roas")
    if (
        (metric in campaign_only and dimension in ("product", "category", "customer"))
        or (metric in ("orders", "units", "aov") and dimension == "campaign")
    ):
        return QueryPlan(
            intent="needs_clarification",
            metric=metric,
            dimension=dimension,
            direction=direction,
            limit=limit,
            time_window=window,
            notes=[f"The available schema does not link {metric} to {dimension}."],
        )
    notes: list[str] = []
    comparison_window = None
    if intent == "explain_change":
        duration = window.end_date - window.start_date
        comparison_window = TimeWindow(
            label=f"previous {window.label}",
            start_date=window.start_date - duration,
            end_date=window.start_date,
        )
        notes.append(f"Compared {window.label} with the previous period of the same length.")
    if intent == "ranking" and direction == "asc" and dimension in ("product", "campaign") and not include_zero:
        entity = "products" if dimension == "product" else "campaigns"
        notes.append(f"Ranked among {entity} with activity in this period.")
    if include_zero and dimension == "product":
        notes.append("Products with zero completed sales are included.")
    return QueryPlan(
        intent=intent,
        metric=metric,
        dimension=dimension,
        direction=direction,
        limit=limit,
        time_window=window,
        comparison_window=comparison_window,
        include_zero_sales=include_zero,
        notes=notes,
    )


def _window_filter(column: str, window: TimeWindow) -> str:
    return (
        f"{column} >= DATE '{window.start_date.isoformat()}' "
        f"AND {column} < DATE '{window.end_date.isoformat()}'"
    )


def _metric_projections(source: Literal["order_item", "order_total", "campaign"]) -> str:
    """Render the canonical metric registry for one fact-table context."""
    column = {
        "order_item": "order_item_expression",
        "order_total": "order_total_expression",
        "campaign": "campaign_expression",
    }[source]
    return ", ".join(
        f"{getattr(definition, column)} AS {name}"
        for name, definition in METRIC_REGISTRY.items()
        if getattr(definition, column) is not None
    )


def build_sql(plan: QueryPlan) -> str:
    """Compile a supported plan using the single metric registry and schema."""
    if plan.intent in ("unsupported", "needs_clarification") or not plan.metric or not plan.time_window:
        raise ValueError("A supported query plan is required to build SQL.")
    metric_def = METRIC_REGISTRY[plan.metric]
    dim = plan.dimension
    window = plan.time_window

    if dim == "campaign" or (dim == "date" and metric_def.family == "campaigns"):
        if metric_def.campaign_expression is None:
            raise ValueError(f"{plan.metric} is not available by campaign.")
        filters = [_window_filter(metric_def.campaign_date_column, window)]
        campaign_table, campaign_metrics_table = metric_def.campaign_tables
        if dim == "date":
            sql = (
                f"SELECT {metric_def.campaign_date_column} AS date, "
                f"{_metric_projections('campaign')}, "
                "SUM(m.sales) AS sales "
                f"FROM {campaign_metrics_table} AS m "
                f"WHERE {' AND '.join(filters)} GROUP BY {metric_def.campaign_date_column}"
            )
            secondary = "date"
        else:
            sql = (
                "SELECT c.id AS id, c.name AS name, c.channel AS channel, "
                f"{_metric_projections('campaign')}, SUM(m.sales) AS sales "
                f"FROM {campaign_table} AS c JOIN {campaign_metrics_table} AS m "
                f"ON {metric_def.campaign_joins[0]} "
                f"WHERE {' AND '.join(filters)} "
                "GROUP BY c.id, c.name, c.channel"
            )
            secondary = "name"
        date_column = metric_def.campaign_date_column
    elif dim == "product" and plan.include_zero_sales:
        if metric_def.order_item_expression is None:
            raise ValueError(f"{plan.metric} cannot be ranked for products.")
        orders_table, order_items_table = metric_def.order_tables[:2]
        subquery_projections = _metric_projections("order_item")
        outer_projections = ", ".join(
            f"COALESCE(a.{name}, 0) AS {name}"
            for name, definition in METRIC_REGISTRY.items()
            if definition.order_item_expression is not None
        )
        sql = (
            "SELECT p.id AS id, p.name AS name, p.category AS category, "
            f"{outer_projections} FROM {metric_def.order_tables[2]} AS p "
            f"LEFT JOIN (SELECT oi.product_id, {subquery_projections} "
            f"FROM {order_items_table} AS oi JOIN {orders_table} AS o "
            f"ON {metric_def.order_joins[0]} "
            f"WHERE {metric_def.order_filter} AND {_window_filter(metric_def.order_date_column, window)} "
            "GROUP BY oi.product_id) AS a ON a.product_id = p.id "
            "GROUP BY p.id, p.name, p.category"
        )
        secondary = "name"
        date_column = metric_def.order_date_column
    else:
        if metric_def.order_total_expression is None:
            raise ValueError(f"{plan.metric} is not available by {dim}.")
        date_alias = metric_def.order_date_column
        if dim == "date":
            group_expr = "o.ordered_at::date"
            group_select = "o.ordered_at::date AS date"
            group_by = "o.ordered_at::date"
            secondary = "date"
        elif dim == "product":
            group_expr = "p.name"
            group_select = "p.name AS name, p.category AS category"
            group_by = "p.id, p.name, p.category"
            secondary = "name"
        elif dim == "category":
            group_expr = "p.category"
            group_select = "p.category AS category"
            group_by = "p.category"
            secondary = "category"
        elif dim == "customer":
            group_expr = "c.id"
            group_select = "c.id AS id, c.segment AS segment, c.region AS region"
            group_by = "c.id, c.segment, c.region"
            secondary = "id"
        else:
            group_expr = ""
            group_select = ""
            group_by = ""
            secondary = "metric"

        if dim == "none":
            orders_table, order_items_table = metric_def.order_tables[:2]
            sql = (
                f"SELECT {_metric_projections('order_total')} "
                f"FROM {orders_table} AS o LEFT JOIN (SELECT order_id, SUM(quantity) AS units "
                f"FROM {order_items_table} GROUP BY order_id) AS i ON i.order_id = o.id "
                f"WHERE {metric_def.order_filter} AND "
                f"{_window_filter(date_alias, window)}"
            )
        else:
            if dim in ("product", "category"):
                from_sql = (
                    f"{metric_def.order_tables[0]} AS o "
                    f"JOIN {metric_def.order_tables[1]} AS oi ON {metric_def.order_joins[0]} "
                    f"JOIN {metric_def.order_tables[2]} AS p ON {metric_def.order_joins[1]}"
                )
                projections = _metric_projections("order_item")
            else:
                from_sql = (
                    f"{metric_def.order_tables[0]} AS o JOIN customers AS c "
                    f"ON {metric_def.order_customer_join} "
                    f"LEFT JOIN (SELECT order_id, SUM(quantity) AS units FROM {metric_def.order_tables[1]} "
                    "GROUP BY order_id) AS i ON i.order_id = o.id"
                )
                projections = _metric_projections("order_total")
            sql = (
                f"SELECT {group_select}, {projections} "
                f"FROM {from_sql} WHERE {metric_def.order_filter} AND "
                f"{_window_filter(date_alias, window)} "
                f"GROUP BY {group_by}"
            )
        date_column = date_alias

    if plan.min_threshold is not None and plan.metric == "roas" and dim == "campaign":
        sql += f" HAVING SUM(m.spend) >= {float(plan.min_threshold)}"
    if plan.intent == "trend" and dim == "date":
        sql += " ORDER BY date ASC"
    elif dim != "none":
        sql += f" ORDER BY {metric_def.order_expression} {plan.direction.upper()}, {secondary} ASC"
    else:
        sql += f" ORDER BY {metric_def.order_expression} {plan.direction.upper()}"
    sql += f" LIMIT {plan.limit}"
    return sql


def check_plan_consistency(sql: str, plan: QueryPlan) -> list[str]:
    """Check ranking SQL's metric, order, bound, date window, status, and tie-breaker."""
    errors: list[str] = []
    try:
        query = parse_one(sql, read="postgres")
    except ParseError:
        return ["SQL could not be parsed for plan consistency."]
    if not isinstance(query, exp.Select):
        return ["Plan SQL must be a SELECT."]
    metric = plan.metric
    if not metric or not plan.time_window:
        return errors

    sql_lower = sql.lower()
    if plan.intent == "explain_change":
        if (
            plan.time_window.start_date.isoformat() not in sql_lower
            or plan.time_window.end_date.isoformat() not in sql_lower
        ):
            errors.append("Date filter does not match the resolved plan window.")
        if plan.comparison_window and (
            plan.comparison_window.start_date.isoformat() not in sql_lower
            or plan.comparison_window.end_date.isoformat() not in sql_lower
        ):
            errors.append("Comparison date filter does not match the resolved plan window.")
    else:
        order = query.args.get("order")
        order_items = order.expressions if order is not None else []
        if not order_items:
            errors.append("ORDER BY is missing.")
        else:
            primary = order_items[0]
            primary_expr = primary.this if isinstance(primary, exp.Ordered) else primary
            primary_name = primary_expr.name.lower() if isinstance(primary_expr, exp.Column) else ""
            expected_order = "date" if plan.intent == "trend" and plan.dimension == "date" else METRIC_REGISTRY[metric].order_expression
            if primary_name != expected_order:
                errors.append(f"ORDER BY must target {expected_order}.")
            if isinstance(primary, exp.Ordered):
                actual_direction = "desc" if primary.args.get("desc") else "asc"
                expected_direction = "asc" if expected_order == "date" else plan.direction
                if actual_direction != expected_direction:
                    errors.append(f"ORDER BY direction is {actual_direction}; plan requires {expected_direction}.")
            if plan.intent == "ranking" and plan.dimension != "none":
                if len(order_items) < 2:
                    errors.append("ORDER BY requires a stable entity-name/id tiebreaker.")
                else:
                    tie = order_items[1]
                    tie_expr = tie.this if isinstance(tie, exp.Ordered) else tie
                    tie_name = tie_expr.name.lower() if isinstance(tie_expr, exp.Column) else ""
                    if tie_name not in {"name", "category", "id", "sku"}:
                        errors.append("ORDER BY tiebreaker must be a stable entity name or id.")
                    if isinstance(tie, exp.Ordered) and tie.args.get("desc"):
                        errors.append("ORDER BY entity tiebreaker must be ascending.")
    limit = query.args.get("limit")
    limit_expr = limit.args.get("expression") if limit is not None else None
    if not isinstance(limit_expr, exp.Literal) or not limit_expr.is_number or int(limit_expr.this) != plan.limit:
        errors.append(f"LIMIT must equal the plan limit {plan.limit}.")


    if plan.intent != "explain_change":
        metric_definition = METRIC_REGISTRY[metric]
        date_column = (
            metric_definition.campaign_date_column
            if plan.dimension == "campaign" or (
                plan.dimension == "date" and metric_definition.family == "campaigns"
            )
            else metric_definition.order_date_column
        )
        table_alias, column_name = date_column.split(".", maxsplit=1)
        date_bounds_match = True
        for operator, bound in (
            (">=", plan.time_window.start_date.isoformat()),
            ("<", plan.time_window.end_date.isoformat()),
        ):
            bound_pattern = (
                rf"\b{re.escape(table_alias)}\s*\.\s*{re.escape(column_name)}\b\s*"
                rf"{re.escape(operator)}\s*(?:date\s*)?(?:cast\(\s*)?"
                rf"'{re.escape(bound)}'"
            )
            if not re.search(bound_pattern, sql_lower):
                date_bounds_match = False
        if not date_bounds_match:
            errors.append("Date filter does not match the resolved plan window.")
    metric_definition = METRIC_REGISTRY[metric]
    uses_order_table = metric_definition.order_total_expression is not None and plan.dimension != "campaign"
    required_order_filter = metric_definition.order_filter
    if uses_order_table and required_order_filter and required_order_filter not in sql_lower:
        errors.append("Completed-order status filter is missing.")
    uses_campaign_metrics = (
        metric_definition.family == "campaigns" and plan.dimension in ("campaign", "date")
    ) or plan.dimension == "campaign"
    if uses_campaign_metrics and "daily_campaign_metrics" not in sql_lower:
        errors.append("Campaign metric source does not match the plan.")
    if not uses_campaign_metrics and "daily_campaign_metrics" in sql_lower:
        errors.append("SQL metric source does not match the plan.")
    if plan.intent == "ranking" and plan.dimension == "product":
        if plan.include_zero_sales and "left join" not in sql_lower:
            errors.append("The plan includes zero-sales products but SQL does not use a LEFT JOIN.")
        if not plan.include_zero_sales and (
            "left join" in sql_lower or "join order_items" not in sql_lower
        ):
            errors.append("Product rankings must include only products with completed sales.")
    if plan.intent == "ranking" and plan.dimension == "campaign" and (
        "join daily_campaign_metrics" not in sql_lower or "left join daily_campaign_metrics" in sql_lower
    ):
        errors.append("Campaign rankings must include only campaigns with period activity.")
    return errors


def metric_value(row: dict[str, Any], metric: str | None) -> float | None:
    """Return one metric value from a result row as a finite float."""
    value = row.get(metric or "")
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)

