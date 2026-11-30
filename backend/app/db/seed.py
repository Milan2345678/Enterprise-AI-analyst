"""Generate deterministic, realistic retail and campaign sample data."""

from __future__ import annotations

import random
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from typing import Any

from faker import Faker
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

from app.config import settings

PRODUCTS = (
    ("Home", ("Linen duvet cover", "Ceramic table lamp", "Wool throw", "Oak side table")),
    ("Beauty", ("Daily face serum", "Mineral sunscreen", "Overnight balm", "Cleansing oil")),
    ("Apparel", ("Cotton overshirt", "Relaxed trousers", "Merino sweater", "Canvas tote")),
    ("Kitchen", ("Stoneware mug", "Chef knife", "Glass carafe", "Linen apron")),
    ("Outdoor", ("Trail bottle", "Packable jacket", "Daypack", "Camp blanket")),
)
CAMPAIGN_DEFINITIONS = (
    ("Spring home refresh", "Paid search", "Google Ads", "Revenue", ["summer bedding", "home decor"], 1.62),
    ("Everyday skincare", "Paid social", "Meta", "Acquisition", ["daily serum", "clean skincare"], 1.10),
    ("Weekend layers", "Paid search", "Google Ads", "Revenue", ["cotton overshirt", "easy layers"], 1.25),
    ("Kitchen essentials", "Paid social", "Meta", "Conversion", ["stoneware mug", "kitchen gifts"], 0.95),
    ("Trail ready", "Paid search", "Google Ads", "Revenue", ["trail bottle", "daypack"], 1.35),
    ("Returning customers", "Email", "Klaviyo", "Retention", ["new arrivals", "member offer"], 0.60),
)
RESET_DEMO_SQL = (
    "TRUNCATE campaign_change_log, daily_campaign_metrics, order_items, "
    "orders, campaigns, products, customers RESTART IDENTITY CASCADE"
)


def _validate_seed_target(
    database_url: str,
    mode: str,
    target_database: str,
    allow_demo_reset: bool,
) -> bool:
    """Validate seed mode and database target before making any database connection."""
    if mode == "off":
        return False
    database = make_url(database_url).database
    if database != target_database:
        raise RuntimeError(
            f"Seed target database {database!r} does not match configured demo database "
            f"{target_database!r}."
        )
    if mode == "reset" and not allow_demo_reset:
        raise RuntimeError("SEED_MODE=reset requires ALLOW_DEMO_RESET=true.")
    return True


def seed_database() -> bool:
    """Seed only the configured demo database, preserving all conversation history."""
    if settings.seed_mode == "off":
        print("Seed mode is off; no data was changed.")
        return False
    database_url = settings.database_admin_url
    if database_url is None or not database_url.get_secret_value():
        raise RuntimeError("DATABASE_ADMIN_URL is required to seed the database.")
    database_url_value = database_url.get_secret_value()
    if not _validate_seed_target(
        database_url_value,
        settings.seed_mode,
        settings.seed_target_db,
        settings.allow_demo_reset,
    ):
        return False

    fake = Faker()
    fake.seed_instance(4217)
    random.seed(4217)
    engine = create_engine(database_url_value, pool_pre_ping=True)
    today = date.today()
    start_date = today - timedelta(days=364)

    with engine.begin() as connection:
        if settings.seed_mode == "if_empty":
            has_existing_data = connection.execute(
                text(
                    "SELECT EXISTS (SELECT 1 FROM products) "
                    "OR EXISTS (SELECT 1 FROM customers) "
                    "OR EXISTS (SELECT 1 FROM orders) "
                    "OR EXISTS (SELECT 1 FROM campaigns) "
                    "OR EXISTS (SELECT 1 FROM daily_campaign_metrics)"
                )
            ).scalar_one()
            if has_existing_data:
                print("Existing retail data found; seed skipped without changing any tables.")
                engine.dispose()
                return False
        elif settings.seed_mode == "reset":
            connection.execute(text(RESET_DEMO_SQL))

        product_rows: list[dict[str, Any]] = []
        for category, names in PRODUCTS:
            for name in names:
                product_rows.append(
                    {
                        "sku": f"{category[:2].upper()}-{len(product_rows) + 1:03}",
                        "name": name,
                        "category": category,
                        "price": Decimal(str(random.randrange(1800, 14900) / 100)).quantize(
                            Decimal("0.01")
                        ),
                    }
                )
        product_ids = [
            connection.execute(
                text(
                    "INSERT INTO products (sku, name, category, price) "
                    "VALUES (:sku, :name, :category, :price) RETURNING id"
                ),
                product,
            ).scalar_one()
            for product in product_rows
        ]
        product_lookup = list(zip(product_ids, product_rows, strict=True))

        customer_rows = [
            {
                "segment": random.choice(["New", "Returning", "Loyal"]),
                "region": fake.state_abbr(),
            }
            for _ in range(500)
        ]
        customer_ids = [
            connection.execute(
                text(
                    "INSERT INTO customers (segment, region) "
                    "VALUES (:segment, :region) RETURNING id"
                ),
                customer,
            ).scalar_one()
            for customer in customer_rows
        ]

        campaigns = [
            {
                "name": name,
                "channel": channel,
                "platform": platform,
                "objective": objective,
                "keywords": keywords,
                "bid_amount": Decimal(str(bid)),
            }
            for name, channel, platform, objective, keywords, bid in CAMPAIGN_DEFINITIONS
        ]
        campaign_ids = [
            connection.execute(
                text(
                    "INSERT INTO campaigns (name, channel, platform, objective, keywords, bid_amount) "
                    "VALUES (:name, :channel, :platform, :objective, :keywords, :bid_amount) "
                    "RETURNING id"
                ),
                campaign,
            ).scalar_one()
            for campaign in campaigns
        ]
        spring_campaign_id = campaign_ids[0]
        change_date = today - timedelta(days=9)
        connection.execute(
            text(
                "INSERT INTO campaign_change_log "
                "(campaign_id, changed_at, setting, previous_value, new_value) "
                "VALUES (:campaign_id, :changed_at, :setting, :previous_value, :new_value)"
            ),
            [
                {
                    "campaign_id": spring_campaign_id,
                    "changed_at": change_date,
                    "setting": "keyword",
                    "previous_value": "linen bedding",
                    "new_value": "summer bedding",
                },
                {
                    "campaign_id": spring_campaign_id,
                    "changed_at": change_date,
                    "setting": "bid",
                    "previous_value": "$1.45",
                    "new_value": "$1.62",
                },
            ],
        )

        order_rows: list[dict[str, Any]] = []
        item_rows: list[dict[str, Any]] = []
        for day_offset in range(365):
            order_date = start_date + timedelta(days=day_offset)
            daily_order_count = random.randint(7, 18)
            for _ in range(daily_order_count):
                order_id = len(order_rows) + 1
                cart_items = random.choices(product_lookup, k=random.choices([1, 2, 3], [55, 35, 10])[0])
                total = Decimal("0.00")
                for product_id, product in cart_items:
                    quantity = random.choices([1, 2], [88, 12])[0]
                    line_total = product["price"] * quantity
                    total += line_total
                    item_rows.append(
                        {
                            "order_id": order_id,
                            "product_id": product_id,
                            "quantity": quantity,
                            "unit_price": product["price"],
                            "line_total": line_total,
                        }
                    )
                order_rows.append(
                    {
                        "customer_id": random.choice(customer_ids),
                        "ordered_at": datetime.combine(
                            order_date,
                            time(hour=random.randrange(8, 23), minute=random.randrange(60)),
                            tzinfo=timezone.utc,
                        ),
                        "status": random.choices(["completed", "shipped", "refunded"], [94, 4, 2])[0],
                        "channel": random.choices(["Online", "Marketplace", "Retail"], [70, 20, 10])[0],
                        "total_amount": total,
                    }
                )

        connection.execute(
            text(
                "INSERT INTO orders (customer_id, ordered_at, status, channel, total_amount) "
                "VALUES (:customer_id, :ordered_at, :status, :channel, :total_amount)"
            ),
            order_rows,
        )
        connection.execute(
            text(
                "INSERT INTO order_items (order_id, product_id, quantity, unit_price, line_total) "
                "VALUES (:order_id, :product_id, :quantity, :unit_price, :line_total)"
            ),
            item_rows,
        )

        metric_rows: list[dict[str, Any]] = []
        dip_start = today - timedelta(days=9)
        for campaign_id, campaign in zip(campaign_ids, campaigns, strict=True):
            for day_offset in range(365):
                metric_date = start_date + timedelta(days=day_offset)
                weekend_factor = 1.16 if metric_date.weekday() >= 5 else 1.0
                impressions = int(random.randrange(4500, 19000) * weekend_factor)
                clicks = max(1, int(impressions * random.uniform(0.018, 0.042)))
                spend = Decimal(str(round(clicks * random.uniform(0.28, 0.88), 2)))
                roas_factor = random.uniform(2.0, 5.2)
                sales = (spend * Decimal(str(roas_factor))).quantize(Decimal("0.01"))

                if (
                    campaign["name"] == "Spring home refresh"
                    and dip_start <= metric_date <= today - timedelta(days=3)
                ):
                    spend = (spend * Decimal("1.12")).quantize(Decimal("0.01"))
                    sales = (sales * Decimal("0.39")).quantize(Decimal("0.01"))

                metric_rows.append(
                    {
                        "campaign_id": campaign_id,
                        "metric_date": metric_date,
                        "spend": spend,
                        "impressions": impressions,
                        "clicks": clicks,
                        "sales": sales,
                    }
                )
        connection.execute(
            text(
                "INSERT INTO daily_campaign_metrics "
                "(campaign_id, metric_date, spend, impressions, clicks, sales) "
                "VALUES (:campaign_id, :metric_date, :spend, :impressions, :clicks, :sales)"
            ),
            metric_rows,
        )

    engine.dispose()
    print(
        "Seeded 20 products, 500 customers, "
        f"{len(order_rows)} orders, and {len(metric_rows)} campaign-days."
    )
    print("The Spring home refresh campaign has a recent seven-day ROAS decline.")
    return True


if __name__ == "__main__":
    seed_database()
