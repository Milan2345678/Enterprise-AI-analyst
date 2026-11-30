"""Optional checks against the configured read-only PostgreSQL connection."""

import shutil
import subprocess
from pathlib import Path

import pytest
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import SQLAlchemyError

from app.config import settings
from app.db.connection import engine
from app.evals.runner import _oracle_sql, load_cases
from app.services.query_plan import build_sql, parse_question
from app.services.sql_safety import validate_and_limit

PROJECT_ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module")
def postgres_transport() -> str:
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
        return "sqlalchemy"
    except SQLAlchemyError as connection_error:
        if shutil.which("docker") is None:
            pytest.skip(f"Configured PostgreSQL is not reachable: {connection_error}")

        database = make_url(settings.database_url.get_secret_value()).database
        probe = subprocess.run(
            [
                "docker", "compose", "exec", "-T", "db", "psql",
                "-X", "-U", "analyst_reader", "-d", database or "retail_analytics",
                "-v", "ON_ERROR_STOP=1", "-c", "SELECT 1",
            ],
            cwd=PROJECT_ROOT,
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
        if probe.returncode:
            pytest.skip(
                "PostgreSQL is not reachable through the configured URL or Docker Compose: "
                f"{connection_error}; {probe.stderr.strip()}"
            )
        return "docker"


def _read_only_query(sql: str, transport: str) -> list[list[str]]:
    if transport == "sqlalchemy":
        with engine.connect() as connection:
            rows = connection.execute(text(sql)).all()
        return [[str(value) for value in row] for row in rows]

    database = make_url(settings.database_url.get_secret_value()).database or "retail_analytics"
    result = subprocess.run(
        [
            "docker", "compose", "exec", "-T", "db", "psql",
            "-X", "-A", "-t", "-F", "|", "-U", "analyst_reader",
            "-d", database, "-v", "ON_ERROR_STOP=1", "-c", sql,
        ],
        cwd=PROJECT_ROOT,
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    return [
        [value.strip() for value in line.split("|")]
        for line in result.stdout.splitlines()
        if line.strip()
    ]


def test_plan_rankings_execute_as_read_only_and_reverse_the_top_entity(postgres_transport):
    high_plan = parse_question("Which products generated the highest revenue in the last 30 days?")
    low_plan = parse_question("Which products generated the lowest revenue in the last 30 days?")
    high_sql = validate_and_limit(build_sql(high_plan))
    low_sql = validate_and_limit(build_sql(low_plan))

    high_names = _read_only_query(f"SELECT name FROM ({high_sql}) AS ranked LIMIT 1", postgres_transport)
    low_names = _read_only_query(f"SELECT name FROM ({low_sql}) AS ranked LIMIT 1", postgres_transport)

    assert high_names
    assert low_names
    assert high_names[0][0] != low_names[0][0]


def test_eval_direction_cases_match_independent_postgres_oracle(postgres_transport):
    for case in load_cases():
        if not case.get("database_oracle"):
            continue
        plan = parse_question(case["question"])
        safe_sql = validate_and_limit(build_sql(plan))
        dimension_key = "category" if plan.dimension == "category" else "name"
        actual_sql = (
            f"SELECT {dimension_key}, {plan.metric} FROM ({safe_sql}) AS ranked LIMIT 1"
        )
        actual_rows = _read_only_query(actual_sql, postgres_transport)
        expected_rows = _read_only_query(_oracle_sql(plan), postgres_transport)

        assert actual_rows, case["question"]
        assert expected_rows, case["question"]
        assert actual_rows[0][0] == expected_rows[0][0], case["question"]
        assert abs(float(actual_rows[0][1]) - float(expected_rows[0][1])) < 0.01, case["question"]


def test_analytics_and_history_roles_have_separate_least_privilege_grants(postgres_transport):
    rows = _read_only_query(
        """
        SELECT r.rolname, r.rolsuper, r.rolcreatedb, r.rolcreaterole,
               r.rolreplication, r.rolbypassrls, r.rolconnlimit,
               COALESCE(array_to_string(r.rolconfig, ','), ''),
               has_table_privilege(r.rolname, 'products', 'SELECT'),
               has_table_privilege(r.rolname, 'products', 'INSERT'),
               has_table_privilege(r.rolname, 'conversations', 'SELECT'),
               has_table_privilege(r.rolname, 'conversations', 'INSERT'),
               has_database_privilege(r.rolname, current_database(), 'TEMP'),
               has_schema_privilege(r.rolname, 'public', 'CREATE'),
               EXISTS (
                   SELECT 1
                   FROM pg_namespace n
                   CROSS JOIN LATERAL aclexplode(
                       COALESCE(n.nspacl, acldefault('n', n.nspowner))
                   ) acl
                   WHERE n.nspname = 'public'
                     AND acl.grantee = 0
                     AND acl.privilege_type = 'CREATE'
               )
        FROM pg_roles r
        WHERE r.rolname IN ('analyst_reader', 'analyst_history')
        ORDER BY r.rolname
        """,
        postgres_transport,
    )
    roles = {row[0]: row for row in rows}
    as_bool = lambda value: value.lower() in {"true", "t"}

    assert set(roles) == {"analyst_history", "analyst_reader"}
    for role in roles.values():
        assert [as_bool(value) for value in role[1:6]] == [False] * 5
        assert [as_bool(value) for value in role[12:15]] == [False] * 3

    reader = roles["analyst_reader"]
    assert [as_bool(value) for value in reader[8:12]] == [True, False, False, False]
    reader_config = reader[7].lower()
    assert "default_transaction_read_only=on" in reader_config
    assert "statement_timeout=10s" in reader_config
    assert "idle_in_transaction_session_timeout=15s" in reader_config

    history = roles["analyst_history"]
    assert [as_bool(value) for value in history[8:12]] == [False, False, True, True]
    history_config = history[7].lower()
    assert "statement_timeout=10s" in history_config
    assert "idle_in_transaction_session_timeout=15s" in history_config


def test_conversation_access_token_column_exists(postgres_transport):
    rows = _read_only_query(
        "SELECT a.attname FROM pg_attribute a "
        "JOIN pg_class c ON c.oid = a.attrelid "
        "JOIN pg_namespace n ON n.oid = c.relnamespace "
        "WHERE n.nspname = 'public' AND c.relname = 'conversations' "
        "AND a.attname = 'access_token_hash' AND NOT a.attisdropped",
        postgres_transport,
    )
    assert rows == [["access_token_hash"]]
