"""Read-only queries backing the dashboard."""

from datetime import date, timedelta
from typing import Any

from sqlalchemy import text
from sqlalchemy.engine import Connection

from app.config import settings


def _float(value: Any) -> float:
    return float(value or 0)


def get_kpis(connection: Connection, days: int) -> dict[str, Any]:
    """Return revenue, order count, ROAS and spend for a rolling period."""
    sales = connection.execute(
        text(
            """
            SELECT COALESCE(SUM(total_amount), 0) AS revenue, COUNT(*) AS orders
            FROM orders
            WHERE status = 'completed'
              AND ordered_at >= CURRENT_DATE - (:days * INTERVAL '1 day')
            """
        ),
        {"days": days},
    ).mappings().one()
    media = connection.execute(
        text(
            """
            SELECT COALESCE(SUM(spend), 0) AS spend,
                   COALESCE(SUM(sales) / NULLIF(SUM(spend), 0), 0) AS roas
            FROM daily_campaign_metrics
            WHERE metric_date >= CURRENT_DATE - :days
            """
        ),
        {"days": days},
    ).mappings().one()
    today = date.today()
    return {
        "revenue": _float(sales["revenue"]),
        "orders": int(sales["orders"]),
        "roas": _float(media["roas"]),
        "spend": _float(media["spend"]),
        "data_mode": settings.data_mode,
        "period_start": (today - timedelta(days=days)).isoformat(),
        "period_end": today.isoformat(),
    }


def get_revenue(connection: Connection, days: int) -> list[dict[str, Any]]:
    """Return the daily completed-order revenue series."""
    rows = connection.execute(
        text(
            """
            SELECT ordered_at::date AS date,
                   COALESCE(SUM(total_amount), 0) AS revenue,
                   COUNT(*) AS orders
            FROM orders
            WHERE status = 'completed'
              AND ordered_at >= CURRENT_DATE - (:days * INTERVAL '1 day')
            GROUP BY ordered_at::date
            ORDER BY date
            """
        ),
        {"days": days},
    ).mappings()
    return [
        {"date": row["date"].isoformat(), "revenue": _float(row["revenue"]), "orders": int(row["orders"])}
        for row in rows
    ]


def get_top_products(connection: Connection, days: int) -> list[dict[str, Any]]:
    """Return the ten products with the highest completed-order revenue."""
    rows = connection.execute(
        text(
            """
            SELECT p.name, p.category, SUM(oi.line_total) AS revenue,
                   SUM(oi.quantity) AS units
            FROM order_items AS oi
            JOIN orders AS o ON o.id = oi.order_id
            JOIN products AS p ON p.id = oi.product_id
            WHERE o.status = 'completed'
              AND o.ordered_at >= CURRENT_DATE - (:days * INTERVAL '1 day')
            GROUP BY p.id, p.name, p.category
            ORDER BY revenue DESC
            LIMIT 10
            """
        ),
        {"days": days},
    ).mappings()
    return [
        {
            "name": row["name"],
            "category": row["category"],
            "revenue": _float(row["revenue"]),
            "units": int(row["units"]),
        }
        for row in rows
    ]


def get_campaigns(connection: Connection, days: int) -> list[dict[str, Any]]:
    """Return campaign totals and their current settings."""
    rows = connection.execute(
        text(
            """
            SELECT c.id, c.name, c.channel, c.keywords, c.bid_amount,
                   COALESCE(SUM(m.spend), 0) AS spend,
                   COALESCE(SUM(m.sales), 0) AS sales,
                   COALESCE(SUM(m.sales) / NULLIF(SUM(m.spend), 0), 0) AS roas,
                   COALESCE(SUM(m.clicks), 0) AS clicks,
                   COALESCE(SUM(m.impressions), 0) AS impressions
            FROM campaigns AS c
            LEFT JOIN daily_campaign_metrics AS m
              ON m.campaign_id = c.id
             AND m.metric_date >= CURRENT_DATE - :days
            GROUP BY c.id, c.name, c.channel, c.keywords, c.bid_amount
            ORDER BY sales DESC, c.name
            """
        ),
        {"days": days},
    ).mappings()
    return [
        {
            "id": int(row["id"]),
            "name": row["name"],
            "channel": row["channel"],
            "spend": _float(row["spend"]),
            "sales": _float(row["sales"]),
            "roas": _float(row["roas"]),
            "clicks": int(row["clicks"]),
            "impressions": int(row["impressions"]),
            "keywords": list(row["keywords"] or []),
            "bid_amount": _float(row["bid_amount"]),
        }
        for row in rows
    ]
