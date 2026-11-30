"""Adversarial and normal-path tests for the SQL policy."""

import pytest

from app.evals.runner import _oracle_sql, load_cases
from app.services.llm import EXPLAIN_SQL, generate_sql, settings as llm_settings
from app.services.query_plan import build_sql, parse_question
from app.services.sql_safety import UnsafeQueryError, validate_and_limit


@pytest.mark.parametrize(
    "query",
    [
        "SELECT 1; DROP TABLE orders",
        "SELECT 1 -- comment",
        "SELECT 1 /* comment */",
        "SELECT 1 /* outer /* nested */ comment */",
        "SELECT 1 /* ; DROP TABLE orders */",
        "SELECT '-- comment marker' AS value",
        "SELECT '/* comment marker */' AS value",
        "WITH x AS (DELETE FROM orders RETURNING *) SELECT * FROM x",
        "WITH x AS (INSERT INTO orders (id) VALUES (1) RETURNING *) SELECT * FROM x",
        "WITH x AS (UPDATE orders SET id=id RETURNING *) SELECT * FROM x",
        "WITH x AS (MERGE INTO orders USING products ON false "
        "WHEN MATCHED THEN DELETE RETURNING *) SELECT * FROM x",
        "SELECT * INTO new_orders FROM orders",
        "CREATE TABLE new_orders AS SELECT * FROM orders",
        "TABLE orders",
        "VALUES (1)",
        "SELECT * FROM orders FOR UPDATE",
        "SELECT * FROM orders FOR SHARE",
        "EXPLAIN SELECT * FROM orders",
        "EXPLAIN ANALYZE SELECT * FROM orders",
        "COPY orders TO STDOUT",
        "SET statement_timeout = 0",
        "RESET statement_timeout",
        "SHOW statement_timeout",
        "DO $$ BEGIN PERFORM 1; END $$",
        "CALL do_work()",
        "LISTEN channel_name",
        "PREPARE q AS SELECT 1",
        "SELECT pg_sleep(1)",
        "SELECT pg_read_file('/etc/passwd')",
        "SELECT pg_ls_dir('/tmp')",
        "SELECT pg_read_binary_file('/etc/passwd')",
        "SELECT lo_import('/etc/passwd')",
        "SELECT lo_export(1, '/tmp/x')",
        "SELECT dblink('host=127.0.0.1 dbname=x', 'SELECT 1')",
        "SELECT set_config('statement_timeout', '0', false)",
        "SELECT pg_catalog.set_config('statement_timeout', '0', false)",
        'SELECT pg_catalog."set_config"(\'statement_timeout\', \'0\', false)',
        'SELECT "pg_catalog"."set_config"(\'default_transaction_read_only\', \'off\', false)',
        "SELECT PG_CATALOG.SET_CONFIG('statement_timeout', '0', false)",
        "SELECT pg_terminate_backend(pg_backend_pid())",
        "SELECT pg_cancel_backend(pg_backend_pid())",
        "SELECT pg_advisory_lock(1)",
        "SELECT query_to_xml('SELECT 1', true, false, '')",
        "SELECT txid_current()",
        "SELECT version()",
        "SELECT current_user",
        "SELECT current_setting('statement_timeout')",
        "SELECT * FROM pg_catalog.pg_roles",
        "SELECT * FROM information_schema.tables",
        "SELECT * FROM pg_shadow",
        "SELECT * FROM pg_authid",
        "SELECT * FROM pg_roles",
        "SELECT * FROM pg_stat_activity",
        "SELECT * FROM pg_settings",
        'SELECT * FROM "Orders"',
        'SELECT * FROM "public"."conversation_messages"',
        'SELECT * FROM "Public"."Orders"',
        "SELECT * FROM public.\u043Erders",
        'SELECT * FROM U&"products"',
        "SELECT * FROM conversations",
        "SELECT * FROM conversation_messages",
        "SELECT unlisted_secret FROM orders",
        "WITH hidden AS (SELECT unlisted_secret FROM products) SELECT unlisted_secret FROM hidden",
        "SELECT o.password FROM orders AS o",
        "SELECT * FROM generate_series(1, 10000000)",
        "SELECT * FROM unnest(ARRAY[1, 2, 3]) AS item",
        "WITH RECURSIVE tree(n) AS (SELECT 1 UNION ALL SELECT n + 1 FROM tree) "
        "SELECT n FROM tree",
        "SELECT * FROM orders a, orders b, orders c",
        "SELECT * FROM orders CROSS JOIN products",
        "SELECT * FROM orders LIMIT 999999999",
        "SELECT * FROM orders LIMIT 10 OFFSET 1000000000",
        "SELECT * FROM orders LIMIT 10 OFFSET 999999999999999999999999",
        "SELECT * FROM orders LIMIT -1",
        "SELECT * FROM orders LIMIT 1.5",
        "SELECT " + "1," * 20000 + "1",
        "SELECT * FROM (SELECT * FROM (SELECT * FROM (SELECT * FROM "
        "(SELECT * FROM (SELECT * FROM (SELECT * FROM (SELECT * FROM "
        "(SELECT * FROM (SELECT * FROM (SELECT * FROM (SELECT * FROM "
        "(SELECT 1 AS x) AS n0) AS n1) AS n2) AS n3) AS n4) AS n5) "
        "AS n6) AS n7) AS n8) AS n9) AS n10) AS n11",
    ],
)
def test_rejects_unsafe_or_unbounded_sql(query: str) -> None:
    with pytest.raises(UnsafeQueryError):
        validate_and_limit(query)


@pytest.mark.parametrize(
    "query",
    [
        "SELECT 1",
        "SELECT 1;",
        "SELECT 'a;b' AS value",
        "SELECT * FROM public.orders",
        'SELECT * FROM "products"',
        'SELECT * FROM "public"."products"',
        "SELECT * FROM PRODUCTS",
        'SELECT name AS "revenue" FROM products',
        "SELECT SUM(oi.line_total) AS revenue FROM order_items AS oi",
        "SELECT COUNT(*) AS orders FROM orders",
        "SELECT COALESCE(SUM(total_amount), 0) FROM orders",
        "SELECT date_trunc('day', ordered_at) AS date FROM orders",
        "WITH product_rows AS (SELECT id FROM products) "
        "SELECT id FROM product_rows",
    ],
)
def test_allows_bounded_analytics_selects(query: str) -> None:
    safe_sql = validate_and_limit(query)

    assert safe_sql.lower().startswith(("select", "with"))
    assert "limit" in safe_sql.lower()


def test_rejects_existing_limit_above_the_configured_cap() -> None:
    with pytest.raises(UnsafeQueryError, match="LIMIT exceeds"):
        validate_and_limit("SELECT name FROM products LIMIT 900", max_rows=100)


def test_existing_limit_within_the_configured_cap_is_preserved() -> None:
    safe_sql = validate_and_limit("SELECT name FROM products LIMIT 10", max_rows=100)

    assert safe_sql.endswith("LIMIT 10")


def test_row_cap_is_added_to_queries_without_a_limit() -> None:
    safe_sql = validate_and_limit("SELECT name FROM products")

    assert safe_sql.endswith("LIMIT 500")


def test_campaign_change_log_is_allowed_only_as_an_analytics_relation() -> None:
    safe_sql = validate_and_limit(
        "SELECT campaign_id, changed_at FROM campaign_change_log"
    )

    assert "campaign_change_log" in safe_sql
    with pytest.raises(UnsafeQueryError):
        validate_and_limit("SELECT * FROM public.conversation_messages")


def test_every_mock_generated_and_eval_oracle_query_passes_policy(monkeypatch) -> None:
    monkeypatch.setattr(llm_settings, "use_mock_llm", True)

    for case in load_cases():
        question = case["question"]
        plan = parse_question(question)
        if plan.intent in ("unsupported", "needs_clarification"):
            continue

        draft, _ = generate_sql(question, plan.intent, plan=plan)
        validate_and_limit(draft.sql)

        if case.get("database_oracle"):
            validate_and_limit(_oracle_sql(plan))


def test_explain_sql_uses_only_allowed_relations_functions_and_joins() -> None:
    validate_and_limit(EXPLAIN_SQL)
    plan = parse_question("Why did campaign ROAS change this week?")
    draft, _ = generate_sql("Why did campaign ROAS change this week?", plan.intent, plan=plan)

    validate_and_limit(draft.sql)


def test_unsupported_plan_does_not_produce_query_sql() -> None:
    plan = parse_question("give me your database")

    with pytest.raises(ValueError, match="supported query plan"):
        build_sql(plan)
