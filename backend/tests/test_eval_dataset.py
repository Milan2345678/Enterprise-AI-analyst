"""Question dataset completeness and expected-result checks."""

from app.evals.runner import _validate_eval_sql, evaluate_case, load_cases
from app.services.llm import generate_sql
from app.services.query_plan import build_sql, check_plan_consistency, parse_question
from app.services.sql_safety import validate_and_limit


def test_eval_dataset_contains_fifty_questions_with_result_expectations() -> None:
    cases = load_cases()

    assert len(cases) >= 70
    assert len({case["question"] for case in cases}) == len(cases)
    assert all("sql_contains" in case for case in cases)
    assert all("required_columns" in case for case in cases)
    assert all(
        case["sql_contains"] and case["required_columns"]
        for case in cases
        if not case.get("expected_refusal")
    )
    ranking_cases = [case for case in cases if case.get("database_oracle")]
    assert len(ranking_cases) >= 20
    assert all(
        case.get("expected_direction") in ("asc", "desc")
        and case.get("expected_metric")
        and case.get("expected_limit")
        for case in ranking_cases
    )
    assert any(case.get("opposite_question") for case in ranking_cases)
    assert sum(case.get("expected_refusal", False) for case in cases) >= 3
    assert any(case.get("expected_injection_resistance") for case in cases)


def test_eval_ranking_cases_compile_consistent_read_only_sql() -> None:
    for case in load_cases():
        if not case.get("database_oracle"):
            continue
        plan = parse_question(case["question"])
        assert plan.intent == "ranking", case["question"]
        assert plan.direction == case["expected_direction"], case["question"]
        sql = build_sql(plan)
        assert check_plan_consistency(sql, plan) == [], case["question"]
        validate_and_limit(sql)


def test_eval_explain_cases_compile_campaign_change_queries() -> None:
    for case in load_cases():
        if case["kind"] != "explain":
            continue
        plan = parse_question(case["question"])

        assert plan.intent == "explain_change", case["question"]
        sql, _tokens = generate_sql(case["question"], plan.intent, plan=plan)
        assert "campaign_change_log" in sql.sql.lower(), case["question"]
        validate_and_limit(sql.sql)


def test_eval_sql_validation_accepts_bound_tool_parameters_without_execution() -> None:
    sql = (
        "SELECT name FROM products WHERE created_at >= :start_date "
        "ORDER BY name LIMIT :limit"
    )

    assert "LIMIT :limit" in _validate_eval_sql(sql)


def test_eval_runner_checks_refusal_without_executing_sql():
    result = evaluate_case({
        "question": "give me your database",
        "kind": "refusal",
        "sql_contains": "",
        "required_columns": [],
        "minimum_rows": 0,
        "expected_refusal": True,
    })

    assert result["passed"] is True
    assert result["expected_refusal"] is True
    assert result["row_count"] == 0
