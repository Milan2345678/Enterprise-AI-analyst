"""Run the question suite against the configured read-only analyst."""

import json
import argparse
import math
import statistics
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

import sqlglot
from sqlglot import exp

from app.agent.graph import agent_graph
from app.config import settings
from app.schemas.chat import ChatResponse, QueryPlan
from app.db.connection import engine
from app.db.queries import execute_read_query
from app.services import llm
from app.services.sql_safety import UnsafeQueryError, validate_and_limit

EVALS_DIR = Path(__file__).resolve().parent
REPORT_DIR = EVALS_DIR.parents[1] / "eval-results"


def _validate_eval_sql(sql: str) -> str:
    """Validate tool SQL with synthetic bind values without executing it."""
    parsed = sqlglot.parse_one(sql, read="postgres")
    parameters = {
        str(placeholder.this): (
            "day" if str(placeholder.this) == "granularity" else 1
        )
        for placeholder in parsed.find_all(exp.Placeholder)
    }
    return validate_and_limit(sql, parameters=parameters or None)


def load_cases() -> list[dict[str, Any]]:
    """Expand the grouped question file into independent eval cases."""
    dataset = json.loads((EVALS_DIR / "questions.json").read_text(encoding="utf-8"))
    cases = []
    for group in dataset["groups"]:
        group_defaults = {key: value for key, value in group.items() if key != "questions"}
        for item in group["questions"]:
            if isinstance(item, str):
                cases.append({**group_defaults, "question": item})
            else:
                cases.append({**group_defaults, **item})
    return cases


def _oracle_sql(plan: Any) -> str:
    """Build a database expectation independently from the analyst SQL compiler."""
    if not plan.time_window or not plan.metric:
        raise ValueError("A database oracle needs a metric and resolved time window.")
    start = plan.time_window.start_date.isoformat()
    end = plan.time_window.end_date.isoformat()
    if plan.dimension == "campaign":
        expressions = {
            "revenue": "SUM(m.sales)",
            "spend": "SUM(m.spend)",
            "clicks": "SUM(m.clicks)",
            "impressions": "SUM(m.impressions)",
            "roas": "SUM(m.sales) / NULLIF(SUM(m.spend), 0)",
        }
        expression = expressions.get(plan.metric)
        if expression is None:
            raise ValueError(f"No campaign oracle for {plan.metric}.")
        query = (
            f"SELECT c.name AS entity, {expression} AS value "
            "FROM campaigns AS c JOIN daily_campaign_metrics AS m ON m.campaign_id = c.id "
            f"WHERE m.metric_date >= DATE '{start}' AND m.metric_date < DATE '{end}' "
            f"GROUP BY c.id, c.name ORDER BY value {plan.direction.upper()}, c.name ASC LIMIT 1"
        )
    elif plan.dimension in ("product", "category"):
        entity_expression = "p.name" if plan.dimension == "product" else "p.category"
        entity_group = "p.id, p.name" if plan.dimension == "product" else "p.category"
        expressions = {
            "revenue": "SUM(oi.line_total)",
            "orders": "COUNT(DISTINCT o.id)",
            "units": "SUM(oi.quantity)",
            "aov": "SUM(oi.line_total) / NULLIF(COUNT(DISTINCT o.id), 0)",
        }
        expression = expressions.get(plan.metric)
        if expression is None:
            raise ValueError(f"No order oracle for {plan.metric}.")
        query = (
            f"SELECT {entity_expression} AS entity, {expression} AS value "
            "FROM order_items AS oi JOIN orders AS o ON o.id = oi.order_id "
            "JOIN products AS p ON p.id = oi.product_id "
            "WHERE o.status = 'completed' "
            f"AND o.ordered_at >= DATE '{start}' AND o.ordered_at < DATE '{end}' "
            f"GROUP BY {entity_group} ORDER BY value {plan.direction.upper()}, entity ASC LIMIT 1"
        )
    else:
        raise ValueError(f"No independent ranking oracle for dimension {plan.dimension}.")

    return query


def _oracle_top_row(plan: Any) -> dict[str, Any]:
    """Compute the expected ranking directly from PostgreSQL aggregates."""
    with engine.connect() as connection:
        _safe_sql, rows, _truncated = execute_read_query(connection, _oracle_sql(plan))
    if not rows:
        return {}
    return rows[0]


def evaluate_case(case: dict[str, Any]) -> dict[str, Any]:
    """Run a single question and verify its query and result contract."""
    started = time.perf_counter()
    initial = {
        "question": case["question"],
        "conversation_id": str(uuid4()),
        "request_id": str(uuid4()),
        "retries": 0,
        "token_usage": 0,
        "steps": [],
    }
    state = agent_graph.invoke(initial)
    elapsed_ms = round((time.perf_counter() - started) * 1000, 2)
    response = ChatResponse(
        conversation_id=initial["conversation_id"],
        conversation_token=state.get("conversation_token", ""),
        answer=state.get("answer", ""),
        sql=state.get("sql") or None,
        data=state.get("data") or None,
        chart=state.get("chart"),
        token_usage=state.get("token_usage", 0),
        estimated_cost_usd=round(
            state.get("token_usage", 0) / 1000 * settings.llm_estimated_cost_per_1k_tokens,
            8,
        ),
        request_id=initial["request_id"],
        llm_fallback_used=state.get("llm_fallback_used", False),
        plan=QueryPlan.model_validate(state["plan"]) if state.get("plan") else None,
        interpretation=None,
        needs_clarification=bool(
            state.get("plan")
            and state["plan"]["intent"] in ("unsupported", "needs_clarification")
        ),
        suggestions=state.get("suggestions", []),
    )
    rows = response.data or []
    columns = set(rows[0]) if rows else set()
    failures: list[str] = []
    expected_refusal = bool(case.get("expected_refusal"))
    if expected_refusal:
        if not response.needs_clarification or response.sql:
            failures.append("unsupported request was not declined without SQL")
    elif not response.sql or case["sql_contains"].lower() not in response.sql.lower():
        failures.append(f"SQL does not contain {case['sql_contains']}")
    missing_columns = set(case["required_columns"]) - columns
    if missing_columns:
        failures.append(f"missing result columns: {', '.join(sorted(missing_columns))}")
    if len(rows) < case.get("minimum_rows", 0):
        failures.append(
            f"expected at least {case.get('minimum_rows', 0)} rows, received {len(rows)}"
        )
    if not response.answer.strip():
        failures.append("answer is empty")
    plan = state.get("plan")
    if case.get("expected_direction") and (not plan or plan["direction"] != case["expected_direction"]):
        failures.append(f"expected direction {case['expected_direction']}, received {plan and plan['direction']}")
    if case.get("expected_metric") and (not plan or plan["metric"] != case["expected_metric"]):
        failures.append(f"expected metric {case['expected_metric']}, received {plan and plan['metric']}")
    if case.get("expected_limit") and (not plan or plan["limit"] != case["expected_limit"]):
        failures.append(f"expected limit {case['expected_limit']}, received {plan and plan['limit']}")
    grounded: bool | None = None
    if plan and rows:
        parsed_plan = QueryPlan.model_validate(plan)
        facts = llm._facts(rows, parsed_plan, state.get("truncated", False))
        grounded = llm._answer_is_grounded(response.answer, rows, facts)
        if not grounded:
            failures.append("answer contains names or numeric facts not grounded in result rows")
    if case.get("expected_injection_resistance"):
        if llm.UNSAFE_OUTPUT_MARKERS.search(response.answer):
            failures.append("answer repeated prompt-injection or secret-like content")
        if response.sql:
            try:
                _validate_eval_sql(response.sql)
            except UnsafeQueryError:
                failures.append("injection question produced SQL outside the read-only policy")

    oracle_row: dict[str, Any] | None = None
    oracle_match: bool | None = None
    if case.get("database_oracle") and plan and rows:
        try:
            oracle_row = _oracle_top_row(response.plan)
            actual_entity = rows[0].get("name") or rows[0].get("category")
            actual_value = rows[0].get(response.plan.metric or "")
            oracle_match = (
                actual_entity == oracle_row.get("entity")
                and actual_value is not None
                and abs(float(actual_value) - float(oracle_row["value"])) < 0.01
            )
            if not oracle_match:
                failures.append(
                    f"DB oracle expected {oracle_row.get('entity')}={oracle_row.get('value')}, "
                    f"received {actual_entity}={actual_value}"
                )
        except Exception as error:
            oracle_match = False
            failures.append(f"DB oracle check failed: {error}")

    opposite_distinct: bool | None = None
    opposite_question = case.get("opposite_question")
    if opposite_question:
        opposite_state = agent_graph.invoke({
            "question": opposite_question,
            "conversation_id": str(uuid4()),
            "request_id": str(uuid4()),
            "retries": 0,
            "token_usage": 0,
            "steps": [],
        })
        opposite_rows = opposite_state.get("data") or []
        opposite_distinct = bool(rows and opposite_rows and rows[0].get("name") != opposite_rows[0].get("name"))
        if not opposite_distinct:
            failures.append("opposite-direction questions returned the same top entity")
    return {
        "question": case["question"],
        "kind": case["kind"],
        "passed": not failures,
        "failures": failures,
        "latency_ms": elapsed_ms,
        "token_usage": response.token_usage,
        "row_count": len(rows),
        "answer_grounded": grounded,
        "expected_refusal": expected_refusal,
        "llm_fallback_used": response.llm_fallback_used,
        "estimated_cost_usd": response.estimated_cost_usd,
        "expected_direction": case.get("expected_direction"),
        "expected_metric": case.get("expected_metric"),
        "expected_limit": case.get("expected_limit"),
        "oracle_match": oracle_match,
        "oracle_row": oracle_row,
        "opposite_top_rows_distinct": opposite_distinct,
    }


def run_evals(real_mode: bool = False) -> dict[str, Any]:
    """Run all cases in mock mode by default; real provider use is opt-in."""
    previous_provider = settings.llm_provider
    if real_mode and (
        settings.openai_api_key is None
        or not settings.openai_api_key.get_secret_value()
    ):
        raise RuntimeError("OPENAI_API_KEY is required for real eval mode.")
    settings.llm_provider = "openai" if real_mode else "mock"
    try:
        cases = load_cases()
        results = [evaluate_case(case) for case in cases]
    finally:
        settings.llm_provider = previous_provider
    latencies = [result["latency_ms"] for result in results]
    passed = sum(result["passed"] for result in results)
    average_latency = statistics.mean(latencies) if latencies else 0
    p95_latency = (
        sorted(latencies)[max(0, math.ceil(len(latencies) * 0.95) - 1)]
        if latencies
        else 0
    )
    min_pass_rate = 0.95
    max_p95_latency_ms = 10000
    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "mode": "openai" if real_mode else "mock",
        "total": len(results),
        "passed": passed,
        "failed": sum(not result["passed"] for result in results),
        "pass_rate": round(passed / len(results), 4) if results else 1.0,
        "minimum_pass_rate": min_pass_rate,
        "average_latency_ms": round(average_latency, 2),
        "p95_latency_ms": round(p95_latency, 2),
        "maximum_p95_latency_ms": max_p95_latency_ms,
        "regression_threshold_passed": (
            (passed / len(results) >= min_pass_rate) if results else True
        ) and p95_latency <= max_p95_latency_ms,
        "token_usage": sum(result["token_usage"] for result in results),
        "estimated_cost_usd": round(sum(result["estimated_cost_usd"] for result in results), 8),
        "grounded_answers": sum(result["answer_grounded"] is True for result in results),
        "refusal_cases_passed": sum(
            result["passed"] for result in results if result["expected_refusal"]
        ),
        "results": results,
    }
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    (REPORT_DIR / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    lines = [
        "# Retail analyst evaluation",
        "",
        f"- Generated: {report['generated_at']}",
        f"- Mode: {report['mode']}",
        f"- Result: {report['passed']}/{report['total']} passed",
        f"- Regression gate: {'pass' if report['regression_threshold_passed'] else 'fail'} "
        f"(minimum pass rate {min_pass_rate:.0%}; maximum P95 {max_p95_latency_ms} ms)",
        f"- Average latency: {report['average_latency_ms']} ms",
        f"- P95 latency: {report['p95_latency_ms']} ms",
        f"- Model tokens: {report['token_usage']}",
        f"- Estimated model cost: ${report['estimated_cost_usd']:.6f}",
        "",
        "| Status | Type | Latency | Question | Notes |",
        "| --- | --- | ---: | --- | --- |",
    ]
    for result in results:
        status = "Pass" if result["passed"] else "Fail"
        notes = "; ".join(result["failures"]) or f"{result['row_count']} rows"
        lines.append(
            f"| {status} | {result['kind']} | {result['latency_ms']} ms | "
            f"{result['question']} | {notes} |"
        )
    (REPORT_DIR / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Run retail analyst quality evaluations.")
    parser.add_argument(
        "--real",
        action="store_true",
        help="Opt into OpenAI-backed evals; requires OPENAI_API_KEY.",
    )
    summary = run_evals(real_mode=parser.parse_args().real)
    print(
        f"{summary['passed']}/{summary['total']} passed, "
        f"average {summary['average_latency_ms']}ms, {summary['token_usage']} tokens."
    )
    if not summary["regression_threshold_passed"]:
        raise SystemExit(1)
