"""MCP database access checks and tool validation."""

import pytest
from contextlib import contextmanager

from app.db.queries import execute_read_query
from app.mcp_server import server
from app.mcp_server.client import (
    MCPToolCallError,
    call_local_tool,
    list_local_resources,
    list_local_tools,
    local_prompt_available,
)
from app.mcp_server.server import _assert_read_only_access
from app.services.sql_safety import UnsafeQueryError


class RoleResult:
    def __init__(self, role: str):
        self.role = role

    def scalar_one(self) -> str:
        return self.role


class RoleConnection:
    def __init__(self, role: str):
        self.role = role

    def execute(self, _query):
        return RoleResult(self.role)


def test_mcp_requires_the_analyst_reader_role() -> None:
    _assert_read_only_access(RoleConnection("analyst_reader"))

    with pytest.raises(PermissionError):
        _assert_read_only_access(RoleConnection("retail_admin"))


def test_query_policy_rejects_writes_before_database_execution() -> None:
    class NoQueryConnection:
        def execute(self, _query):
            raise AssertionError("unsafe query reached the database")

    with pytest.raises(UnsafeQueryError):
        execute_read_query(NoQueryConnection(), "DELETE FROM orders")  # type: ignore[arg-type]


class FakeResult:
    def scalar_one(self):
        return "analyst_reader"

    def mappings(self):
        return iter([{"id": 1, "name": "Fixture", "revenue": 12.0}])

    def close(self):
        pass


class FakeConnection:
    def execution_options(self, **_kwargs):
        return self

    def execute(self, _query, _parameters=None):
        return FakeResult()


class FakeEngine:
    @contextmanager
    def connect(self):
        yield FakeConnection()


def test_local_mcp_client_discovers_allowlisted_tools_and_resources():
    tools = list_local_tools()

    assert {
        "run_sql_query",
        "get_sales",
        "get_product_performance",
        "get_campaign_performance",
        "compare_campaigns",
        "get_roas_trend",
        "list_tables",
    }.issubset(set(tools))
    assert "retail://schema" in list_local_resources()
    assert local_prompt_available("retail_analysis_instructions")


def test_local_mcp_client_successful_tool_call_uses_reader_role(monkeypatch):
    monkeypatch.setattr(server, "engine", FakeEngine())

    result = call_local_tool("get_product_performance", {
        "start_date": "2026-10-01",
        "end_date": "2026-11-01",
        "metric": "revenue",
        "direction": "desc",
        "limit": 5,
    })

    assert result["rows"][0]["name"] == "Fixture"
    assert result["row_count"] == 1
    assert result["truncated"] is False


def test_local_mcp_client_rejects_invalid_args_and_writes(monkeypatch):
    monkeypatch.setattr(server, "engine", FakeEngine())

    with pytest.raises(MCPToolCallError):
        call_local_tool("get_product_performance", {
            "start_date": "2026-10-01",
            "end_date": "2026-11-01",
            "limit": 1000,
        })

    with pytest.raises(MCPToolCallError):
        call_local_tool("run_sql_query", {"sql": "DELETE FROM orders"})
