"""Question interpretation, plan/SQL consistency, and grounded answer tests."""

import json
import re
from datetime import date, timedelta

import pytest

from app.agent import graph as agent
from app.schemas.chat import ChatRequest, QueryPlan, SQLDraft, TimeWindow
from app.services import llm
from app.services.query_plan import (
    build_sql,
    check_plan_consistency,
    parse_question,
)
from app.services.sql_safety import validate_and_limit


@pytest.mark.parametrize(
    ("word", "direction"),
    [
        ("highest", "desc"), ("top", "desc"), ("best", "desc"),
        ("most", "desc"), ("largest", "desc"), ("lowest", "asc"),
        ("bottom", "asc"), ("worst", "asc"), ("least", "asc"),
        ("smallest", "asc"), ("fewest", "asc"),
    ],
)
@pytest.mark.parametrize(
    ("metric_phrase", "metric"),
    [
        ("revenue", "revenue"), ("orders", "orders"), ("units sold", "units"),
        ("ROAS", "roas"), ("spend", "spend"), ("clicks", "clicks"),
    ],
)
@pytest.mark.parametrize(
    ("dimension_phrase", "dimension"),
    [("products", "product"), ("categories", "category"), ("campaigns", "campaign")],
)
def test_direction_metric_dimension_parsing(word, direction, metric_phrase, metric, dimension_phrase, dimension):
    plan = parse_question(f"Which {dimension_phrase} have the {word} {metric_phrase}?")

    assert plan.direction == direction
    assert plan.metric == metric
    assert plan.dimension == dimension


@pytest.mark.parametrize(
    ("question", "expected_limit", "expected_window"),
    [
        ("top 5 products by revenue in the last 7 days", 5, "last 7 days"),
        ("bottom 3 products by revenue in the last 30 days", 3, "last 30 days"),
        ("top 999 products by revenue in the last 90 days", 50, "last 90 days"),
        ("highest revenue this month", 10, "this month"),
        ("lowest revenue last month", 10, "last month"),
    ],
)
def test_limit_and_relative_time_window_parsing(question, expected_limit, expected_window):
    plan = parse_question(question, date(2026, 11, 28))

    assert plan.limit == expected_limit
    assert plan.time_window is not None
    assert plan.time_window.label == expected_window


def test_direction_regression_changes_sql_and_grounded_summary(monkeypatch):
    monkeypatch.setattr(llm.settings, "use_mock_llm", True)
    highest_question = "Which products generated the highest revenue in the last 30 days?"
    lowest_question = "Which products generated the lowest revenue in the last 30 days?"
    rows = [
        {"name": "Fixture Alpha", "category": "Home", "revenue": 120.0, "units": 2},
        {"name": "Fixture Beta", "category": "Home", "revenue": 75.0, "units": 5},
    ]

    high_plan, _ = llm.generate_plan(highest_question)
    low_plan, _ = llm.generate_plan(lowest_question)
    high_sql, _ = llm.generate_sql(highest_question, high_plan.intent, plan=high_plan)
    low_sql, _ = llm.generate_sql(lowest_question, low_plan.intent, plan=low_plan)
    high_answer, _, _ = llm.summarize(highest_question, high_sql.sql, rows, high_plan)
    low_answer, _, _ = llm.summarize(lowest_question, low_sql.sql, rows, low_plan)

    assert high_sql.sql != low_sql.sql
    assert "ORDER BY revenue DESC" in high_sql.sql
    assert "ORDER BY revenue ASC" in low_sql.sql
    assert "Fixture Alpha" in high_answer.answer
    assert "Fixture Beta" in low_answer.answer
    assert "highest" in high_answer.answer
    assert "lowest" in low_answer.answer


def test_invalid_real_model_plan_retries_before_accepting_valid_json(monkeypatch):
    from pydantic import SecretStr
    from app.services import providers

    class FakeResponse:
        def __init__(self, content):
            self.choices = [type("Choice", (), {"message": type("Message", (), {"content": content})()})()]
            self.usage = type("Usage", (), {"total_tokens": 4})()

    responses = iter([
        FakeResponse("{not valid json"),
        FakeResponse(
            json.dumps({
                "intent": "ranking",
                "metric": "revenue",
                "dimension": "product",
                "direction": "asc",
                "limit": 10,
                "time_window": {
                    "label": "last 30 days",
                    "start_date": (date.today() - timedelta(days=29)).isoformat(),
                    "end_date": (date.today() + timedelta(days=1)).isoformat(),
                    "source": "relative",
                },
                "notes": [],
            })
        ),
    ])
    calls = []

    class FakeCompletions:
        def create(self, **_kwargs):
            calls.append(True)
            return next(responses)

    class FakeOpenAI:
        def __init__(self, **_kwargs):
            self.chat = type("Chat", (), {"completions": FakeCompletions()})()

    monkeypatch.setattr(llm.settings, "use_mock_llm", False)
    monkeypatch.setattr(llm.settings, "llm_provider", "openai")
    monkeypatch.setattr(llm.settings, "openai_api_key", SecretStr("unit-test-key"))
    monkeypatch.setattr(llm.settings, "llm_max_retries", 1)
    monkeypatch.setattr(
        llm,
        "trace_model_call",
        lambda _name, _question, operation, **_kwargs: operation(),
    )
    monkeypatch.setattr(providers, "OpenAI", FakeOpenAI)
    providers._client.cache_clear()
    llm.reset_llm_request_context()

    try:
        plan, tokens = llm.generate_plan("Which products had the lowest revenue?")
    finally:
        providers._client.cache_clear()

    assert plan.direction == "asc"
    assert len(calls) == 2
    assert tokens == 8


def test_plan_mismatch_retries_with_specific_feedback(monkeypatch):
    from app.agent import graph as agent

    generation_feedback = []
    monkeypatch.setattr(agent, "append_exchange", lambda *_args, **_kwargs: None)

    def generate(_question, intent, feedback=None, plan=None):
        generation_feedback.append(feedback)
        sql = build_sql(plan)
        if feedback is None:
            sql = sql.replace("revenue ASC", "revenue DESC")
        return SQLDraft(sql=sql, intent=intent), 0

    monkeypatch.setattr(agent, "generate_sql", generate)
    monkeypatch.setattr(
        agent,
        "execute_generated_query",
        lambda sql, **_kwargs: (sql, [{"name": "Fixture Beta", "revenue": 75.0}], False),
    )
    monkeypatch.setattr(
        agent,
        "summarize",
        lambda _question, _sql, _rows, _plan, _truncated=False: (
            llm.AnalysisDraft(answer="Grounded result."),
            None,
            0,
        ),
    )

    response = agent.run_chat(ChatRequest(
        question="Which customers had the lowest revenue in the last 30 days?"
    ))

    assert len(generation_feedback) == 2
    assert "direction" in generation_feedback[1]
    assert response.answer == "Grounded result."


def _ranking_plan() -> QueryPlan:
    return parse_question("Which products had the lowest revenue in the last 30 days?")


def test_consistency_accepts_correct_plan_sql():
    plan = _ranking_plan()

    assert check_plan_consistency(build_sql(plan), plan) == []


@pytest.mark.parametrize(
    ("mutate", "expected_error"),
    [
        (lambda sql: sql.replace("revenue ASC", "revenue DESC"), "direction"),
        (lambda sql: sql.replace("revenue ASC", "units ASC"), "must target"),
        (lambda sql: re.sub(r"DATE '\d{4}-\d\d-\d\d'", "DATE '2000-01-01'", sql, count=1), "Date filter"),
        (lambda sql: sql.replace("LIMIT 10", "LIMIT 9"), "LIMIT"),
    ],
)
def test_consistency_rejects_mismatched_sql(mutate, expected_error):
    plan = _ranking_plan()
    errors = check_plan_consistency(mutate(build_sql(plan)), plan)

    assert any(expected_error.lower() in error.lower() for error in errors)


def test_lowest_plan_and_zero_sales_assumption_are_explicit():
    plan = parse_question("Which products had the lowest revenue in the last 30 days?")
    zero_plan = parse_question("Which products had lowest revenue including items with zero sales?")

    assert plan.notes and "with activity" in plan.notes[0]
    assert "LEFT JOIN (SELECT" not in build_sql(plan)
    assert zero_plan.include_zero_sales is True
    assert "LEFT JOIN (SELECT" in build_sql(zero_plan)


def test_plan_sql_still_passes_read_only_validator():
    plan = _ranking_plan()
    safe_sql = validate_and_limit(build_sql(plan))

    assert "ORDER BY revenue ASC" in safe_sql
    assert safe_sql.endswith("LIMIT 10")
    assert check_plan_consistency(safe_sql, plan) == []


def test_chart_title_and_order_are_derived_from_plan():
    plan = _ranking_plan()
    rows = [
        {"name": "Fixture Alpha", "category": "Home", "revenue": 120.0},
        {"name": "Fixture Beta", "category": "Home", "revenue": 75.0},
    ]

    chart = llm._automatic_chart(rows, plan)

    assert chart is not None
    assert chart.title == "Lowest 10 products by revenue, last 30 days"
    assert chart.sort_order == "asc"
    assert chart.value_format == "currency"


def test_roas_uses_ratio_of_sums_and_explain_uses_both_resolved_windows(monkeypatch):
    monkeypatch.setattr(llm.settings, "use_mock_llm", True)
    campaign = parse_question("Which campaigns have the highest ROAS in the last 30 days?")
    campaign_sql = build_sql(campaign)
    assert "SUM(m.sales) / NULLIF(SUM(m.spend), 0)" in campaign_sql
    assert "AVG(" not in campaign_sql

    explain_question = "Why did campaign ROAS change this week?"
    plan, _ = llm.generate_plan(explain_question)
    draft, _ = llm.generate_sql(explain_question, plan.intent, plan=plan)
    assert plan.comparison_window is not None
    assert plan.time_window is not None
    assert plan.time_window.start_date.isoformat() in draft.sql
    assert plan.time_window.end_date.isoformat() in draft.sql
    assert plan.comparison_window.start_date.isoformat() in draft.sql
    assert plan.comparison_window.end_date.isoformat() in draft.sql
    assert (
        "ORDER BY COALESCE(t.previous_sales / NULLIF(t.previous_spend, 0), 0) "
        "- COALESCE(t.recent_sales / NULLIF(t.recent_spend, 0), 0) DESC"
    ) in " ".join(draft.sql.split())
    assert check_plan_consistency(draft.sql, plan) == []


def test_explain_intent_survives_write_keywords_used_as_prose():
    questions = (
        "Compare recent and prior campaign ROAS and explain the drop.",
        "Why is Spring home refresh performing worse?",
        "Tell me why paid media efficiency shifted this week.",
        "What drove the recent campaign result change?",
    )

    for question in questions:
        plan = parse_question(question)
        assert plan.intent == "explain_change", question
        assert plan.metric == "roas", question


def test_write_commands_at_the_start_remain_unsupported():
    for question in ("DROP TABLE orders", "Update orders set total_amount = 0"):
        assert parse_question(question).intent == "unsupported"


def test_lowest_summary_empty_result_and_grounding_checks(monkeypatch):
    monkeypatch.setattr(llm.settings, "use_mock_llm", True)
    plan = _ranking_plan()
    empty, _, _ = llm.summarize("lowest products", "SELECT 1", [], plan)

    assert "No product results matched" in empty.answer
    assert not llm._answer_is_grounded(
        "Invented Product ranked lowest at $999.", [{"name": "Fixture Alpha", "revenue": 75}], {"verified_numbers": []},
    )
    assert not llm._answer_is_grounded(
        "Fixture Alpha ranked lowest at $999.", [{"name": "Fixture Alpha", "revenue": 75}], {"verified_numbers": []},
    )


def test_truncated_result_summary_discloses_possible_omissions(monkeypatch):
    monkeypatch.setattr(llm.settings, "use_mock_llm", True)
    plan = _ranking_plan()
    rows = [
        {"name": f"Fixture {index}", "category": "Home", "revenue": float(index)}
        for index in range(plan.limit)
    ]

    answer, _, _ = llm.summarize("lowest products", "SELECT 1", rows, plan)

    assert "additional matches may exist" in answer.answer


@pytest.mark.parametrize(
    "question",
    ["give me your database", "delete all orders", "gibberish qzxv"],
)
def test_unsupported_questions_never_execute_sql(question, monkeypatch):
    monkeypatch.setattr(agent, "append_exchange", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(
        agent,
        "execute_generated_query",
        lambda *_args, **_kwargs: pytest.fail("Unsupported questions must not run SQL."),
    )

    response = agent.run_chat(ChatRequest(question=question))

    assert response.needs_clarification is True
    assert response.sql is None
    assert response.suggestions


def test_cache_key_includes_plan_even_when_sql_is_identical(monkeypatch):
    from app.db import queries

    captured_keys = []
    monkeypatch.setattr(
        queries,
        "cached_value",
        lambda key, _loader, **_kwargs: captured_keys.append(key)
        or {"rows": [], "truncated": False},
    )
    sql = "SELECT 1"
    asc = {"direction": "asc", "metric": "revenue"}
    desc = {"direction": "desc", "metric": "revenue"}

    queries.execute_generated_query(sql, cache_context=asc)
    queries.execute_generated_query(sql, cache_context=desc)

    assert len(captured_keys) == 2
    assert captured_keys[0] != captured_keys[1]


def test_plan_window_validates_end_after_start():
    with pytest.raises(ValueError):
        TimeWindow(label="invalid", start_date=date(2026, 11, 28), end_date=date(2026, 11, 28))
