"""Typed operation registry and shared SQL execution policy tests."""

from datetime import date

import pytest

from app.agent import graph
from app.services.analytics_tools import (
    build_tool_query,
    execute_analytics_tool,
    select_plan_tool,
)
from app.services.query_plan import parse_question
from app.services.sql_safety import UnsafeQueryError, validate_and_limit


def _dates():
    return {"start_date": "2026-10-01", "end_date": "2026-11-01"}


def test_registry_builds_parameterized_product_operation_with_bounded_limit():
    query = build_tool_query(
        "get_product_performance",
        {**_dates(), "metric": "revenue", "direction": "asc", "limit": 5},
    )
    safe_sql = validate_and_limit(query.sql, parameters=query.parameters)

    assert "ORDER BY revenue ASC" in safe_sql
    assert safe_sql.endswith("LIMIT :limit")
    assert query.parameters["limit"] == 5
    assert query.parameters["start_date"] == date(2026, 10, 1)


def test_category_performance_query_groups_only_by_category():
    query = build_tool_query(
        "get_product_performance",
        {**_dates(), "dimension": "category"},
    )
    safe_sql = validate_and_limit(query.sql, parameters=query.parameters)

    assert "p.category AS category" in safe_sql
    assert "p.name AS name" not in safe_sql
    assert "GROUP BY p.category" in safe_sql


@pytest.mark.parametrize(
    "call",
    [
        lambda: build_tool_query("unknown", _dates()),
        lambda: build_tool_query("get_product_performance", {
            **_dates(), "limit": 1000,
        }),
        lambda: build_tool_query("get_product_performance", {
            "start_date": "2026-11-01", "end_date": "2026-10-01",
        }),
        lambda: build_tool_query("get_product_performance", {
            **_dates(), "metric": "pg_sleep",
        }),
        lambda: build_tool_query("compare_campaigns", {
            **_dates(), "campaign_ids": [1, 1],
        }),
    ],
)
def test_registry_rejects_unknown_or_out_of_bounds_arguments(call):
    with pytest.raises((ValueError, TypeError)):
        call()


def test_parameterized_execution_uses_the_shared_read_only_validator():
    class FakeResult:
        def mappings(self):
            return iter([{"name": "Fixture", "revenue": 12.0}])

        def close(self):
            pass

    class FakeConnection:
        def __init__(self):
            self.sql = None
            self.parameters = None

        def execution_options(self, **_kwargs):
            return self

        def execute(self, statement, parameters):
            self.sql = str(statement)
            self.parameters = parameters
            return FakeResult()

    connection = FakeConnection()
    sql, rows, truncated = execute_analytics_tool(
        connection,
        "get_product_performance",
        {**_dates(), "limit": 4},
    )

    assert "LIMIT :limit" in sql
    assert connection.parameters["limit"] == 4
    assert rows == [{"name": "Fixture", "revenue": 12.0}]
    assert truncated is False


def test_parameterized_limit_cannot_exceed_server_cap():
    with pytest.raises(UnsafeQueryError, match="LIMIT exceeds"):
        validate_and_limit(
            "SELECT name FROM products LIMIT :limit",
            max_rows=5,
            parameters={"limit": 6},
        )


def test_plan_selects_a_registered_operation_for_common_product_rankings():
    plan = parse_question("Which products had the lowest revenue in the last 30 days?")

    selected = select_plan_tool(plan)

    assert selected is not None
    name, arguments = selected
    assert name == "get_product_performance"
    assert arguments["direction"] == "asc"
    assert arguments["metric"] == "revenue"


def test_agent_caps_tool_calls_and_routes_tool_failures_to_validated_sql(monkeypatch):
    plan = parse_question("Which products had the highest revenue in the last 30 days?")
    observed = []

    def fake_call(name, args):
        observed.append((name, args))
        raise RuntimeError("private database detail")

    monkeypatch.setattr(graph, "call_local_tool", fake_call)
    state = {
        "question": "Which products had the highest revenue in the last 30 days?",
        "plan": plan.model_dump(mode="json"),
        "tool_iterations": 0,
        "steps": [],
    }

    result = graph.execute_tool_node(state)

    assert len(observed) == 1
    assert result["tool_iterations"] == graph.MAX_TOOL_CALL_ITERATIONS
    assert result["error"].startswith("The bounded analytics operation")
    assert "private database detail" not in result["error"]
    assert graph._after_tool({**state, **result}) == "generate_sql"
