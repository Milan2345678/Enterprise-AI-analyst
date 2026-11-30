"""HTTP contract tests for the dashboard routes."""

import pytest
from fastapi.testclient import TestClient

from app.db.connection import get_connection
from app.main import app
from app.routers import dashboard


@pytest.fixture
def client():
    app.dependency_overrides[get_connection] = lambda: object()
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


def test_kpi_endpoint_returns_the_dashboard_contract(client, monkeypatch) -> None:
    monkeypatch.setattr(
        dashboard,
        "get_kpis",
        lambda _connection, _days: {
            "revenue": 1234.5,
            "orders": 42,
            "roas": 3.2,
            "spend": 385.0,
            "data_mode": "sample",
            "period_start": "2026-10-01",
            "period_end": "2026-10-31",
        },
    )

    response = client.get("/api/kpis?days=30")

    assert response.status_code == 200
    assert response.json()["orders"] == 42
    assert response.json()["data_mode"] == "sample"


@pytest.mark.parametrize(
    ("path", "function_name", "fixture_data"),
    [
        ("/api/revenue", "get_revenue", [{"date": "2026-10-01", "revenue": 120.0, "orders": 3}]),
        (
            "/api/top-products",
            "get_top_products",
            [{"name": "Stoneware mug", "category": "Kitchen", "revenue": 120.0, "units": 8}],
        ),
        (
            "/api/campaigns",
            "get_campaigns",
            [{
                "id": 1,
                "name": "Spring home refresh",
                "channel": "Paid search",
                "spend": 100.0,
                "sales": 300.0,
                "roas": 3.0,
                "clicks": 30,
                "impressions": 1000,
                "keywords": ["summer bedding"],
                "bid_amount": 1.62,
            }],
        ),
    ],
)
def test_dashboard_collections_return_json(
    client, monkeypatch, path, function_name, fixture_data
) -> None:
    monkeypatch.setattr(dashboard, function_name, lambda _connection, _days: fixture_data)

    response = client.get(f"{path}?days=30")

    assert response.status_code == 200
    assert response.json() == fixture_data


def test_dashboard_rejects_an_out_of_range_period(client) -> None:
    response = client.get("/api/kpis?days=0")

    assert response.status_code == 422
