"""Parse, restrict and cap model-generated PostgreSQL queries."""

import re
from collections.abc import Mapping
from typing import Any

import sqlglot
from sqlglot import exp
from sqlglot.errors import ParseError, TokenError
from sqlglot.optimizer.scope import Scope, traverse_scope

from app.config import settings
from app.services.query_plan import METRIC_REGISTRY, SCHEMA_DESCRIPTION

COMMENT_MARKER = re.compile(r"--|/\*|\*/")
UNICODE_QUOTED_IDENTIFIER = re.compile(r'(?i)\bu\s*&\s*"')
SCHEMA_TABLES = re.findall(
    r"(?m)^\s*-\s+([a-z][a-z0-9_]*)\(([^)]*)\)",
    SCHEMA_DESCRIPTION,
)
APPROVED_RELATIONS = frozenset(table for table, _columns in SCHEMA_TABLES)
SCHEMA_IDENTIFIERS = {
    name.strip()
    for _table, columns in SCHEMA_TABLES
    for name in columns.split(",")
}
GENERATED_IDENTIFIERS = {
    "a", "b", "c", "i", "m", "o", "oi", "p", "t",
    "aov", "bounds", "category", "changes", "channel", "current_roas",
    "date", "entity", "id", "name", "orders", "previous_clicks",
    "previous_impressions", "previous_roas", "previous_sales",
    "previous_spend", "prior_end", "prior_start", "recent_clicks",
    "recent_end", "recent_impressions", "recent_sales", "recent_spend",
    "recent_start", "region", "revenue", "roas", "sales", "segment",
    "spend", "units", "value",
}
APPROVED_IDENTIFIERS = (
    APPROVED_RELATIONS | SCHEMA_IDENTIFIERS | GENERATED_IDENTIFIERS | {"public"}
)
APPROVED_COLUMNS = frozenset(
    column.lower() for column in SCHEMA_IDENTIFIERS | GENERATED_IDENTIFIERS
)
SAFE_FUNCTIONS = {
    "ABS",
    "AND",
    "AVG",
    "CAST",
    "COALESCE",
    "COUNT",
    "CURRENT_DATE",
    "DATE_TRUNC",
    "EXTRACT",
    "GROUP_CONCAT",
    "GREATEST",
    "LEAST",
    "LOWER",
    "MAX",
    "MIN",
    "NULLIF",
    "OR",
    "ROUND",
    "SUM",
    "TIMESTAMP_TRUNC",
    "UPPER",
}
FORBIDDEN_NODE_NAMES = {
    "Alter",
    "Analyze",
    "Attach",
    "Command",
    "Copy",
    "Create",
    "Delete",
    "Detach",
    "Drop",
    "Execute",
    "ExecuteSql",
    "Grant",
    "Insert",
    "Into",
    "Lock",
    "Merge",
    "Pragma",
    "Revoke",
    "Set",
    "Transaction",
    "TruncateTable",
    "Update",
    "Use",
    "Vacuum",
    "Values",
}
FORBIDDEN_SPECIAL_NODE_NAMES = {
    "CurrentCatalog",
    "CurrentDatabase",
    "CurrentRole",
    "CurrentSchema",
    "CurrentUser",
    "SessionUser",
}


class UnsafeQueryError(ValueError):
    """Raised when SQL is not a single, bounded, read-only SELECT."""


def _identifier_text(identifier: exp.Identifier) -> str:
    value = identifier.this
    return value if isinstance(value, str) else str(value)


def _validate_identifiers(query: exp.Expression) -> None:
    for identifier in query.find_all(exp.Identifier):
        name = _identifier_text(identifier)
        if not name.isascii():
            raise UnsafeQueryError("Non-ASCII identifiers are not allowed.")
        if identifier.args.get("quoted") and (
            name != name.lower() or name not in APPROVED_IDENTIFIERS
        ):
            raise UnsafeQueryError("Quoted identifiers must be approved lowercase names.")


def _validate_relations(query: exp.Expression) -> None:
    for scope in traverse_scope(query):
        for _alias, (_node, source) in scope.selected_sources.items():
            if isinstance(source, Scope):
                continue
            if not isinstance(source, exp.Table) or not isinstance(source.this, exp.Identifier):
                raise UnsafeQueryError("Table-valued functions and non-table sources are not allowed.")

            relation_name = _identifier_text(source.this)
            if not relation_name.isascii() or relation_name.lower() not in APPROVED_RELATIONS:
                raise UnsafeQueryError("The query references a relation outside the analytics allowlist.")
            if source.catalog:
                raise UnsafeQueryError("Catalog-qualified relations are not allowed.")
            if source.db:
                schema = source.args["db"]
                schema_name = _identifier_text(schema) if isinstance(schema, exp.Identifier) else str(schema)
                if schema_name.lower() != "public":
                    raise UnsafeQueryError("Only relations in the public schema are allowed.")


def _validate_columns(query: exp.Expression) -> None:
    for column in query.find_all(exp.Column):
        name = column.name
        if name == "*":
            continue
        if not name.isascii() or name.lower() not in APPROVED_COLUMNS:
            raise UnsafeQueryError("The query references a column outside the analytics allowlist.")


def _validate_complexity(query: exp.Expression, sql: str) -> None:
    nodes = list(query.walk())
    if len(nodes) > settings.query_max_ast_nodes:
        raise UnsafeQueryError("The query is too structurally complex.")

    max_depth = 0
    for node in nodes:
        depth = 0
        parent = node.parent
        while parent is not None:
            if isinstance(parent, (exp.Subquery, exp.CTE)):
                depth += 1
            parent = parent.parent
        max_depth = max(max_depth, depth)
    if max_depth > settings.query_max_nesting_depth:
        raise UnsafeQueryError("The query exceeds the maximum subquery or CTE nesting depth.")

    joins = list(query.find_all(exp.Join))
    if len(joins) > settings.query_max_joins:
        raise UnsafeQueryError("The query contains too many joins.")
    for join in joins:
        if join.args.get("kind") == "CROSS":
            raise UnsafeQueryError("CROSS JOIN is not allowed.")
        if join.args.get("on") is None and not join.args.get("using"):
            raise UnsafeQueryError("Comma joins and joins without a condition are not allowed.")

    with_clauses = list(query.find_all(exp.With))
    if any(clause.args.get("recursive") for clause in with_clauses):
        raise UnsafeQueryError("Recursive CTEs are not allowed.")


def _integer_literal(
    expression: exp.Expression | None,
    label: str,
    parameters: Mapping[str, Any] | None = None,
) -> int:
    if isinstance(expression, exp.Placeholder):
        name = str(expression.this)
        value = parameters.get(name) if parameters is not None else None
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise UnsafeQueryError(f"The query {label} parameter must be a non-negative integer.")
        return value
    if (
        not isinstance(expression, exp.Literal)
        or not expression.is_number
        or not str(expression.this).isdigit()
    ):
        raise UnsafeQueryError(f"The query {label} must be a non-negative integer literal.")
    return int(expression.this)


def validate_and_limit(
    sql: str,
    max_rows: int | None = None,
    parameters: Mapping[str, Any] | None = None,
) -> str:
    """Validate one allowlisted PostgreSQL SELECT and enforce query bounds."""
    statement = sql.strip()
    if not statement:
        raise UnsafeQueryError("SQL is empty.")
    if len(statement) > settings.query_max_length:
        raise UnsafeQueryError("The query exceeds the maximum SQL length.")
    if COMMENT_MARKER.search(statement):
        raise UnsafeQueryError("SQL comments are not allowed.")
    if UNICODE_QUOTED_IDENTIFIER.search(statement):
        raise UnsafeQueryError("Unicode-escaped quoted identifiers are not allowed.")

    try:
        tokens = sqlglot.tokenize(statement, read="postgres")
    except TokenError as error:
        raise UnsafeQueryError("SQL could not be tokenized as PostgreSQL.") from error
    if not tokens or tokens[0].text.upper() not in {"SELECT", "WITH"}:
        raise UnsafeQueryError("The query must start with SELECT or WITH ... SELECT.")

    try:
        parsed_statements = [item for item in sqlglot.parse(statement, read="postgres") if item]
    except ParseError as error:
        raise UnsafeQueryError("SQL could not be parsed as PostgreSQL.") from error

    if len(parsed_statements) != 1:
        raise UnsafeQueryError("Only one SQL statement is allowed.")

    query = parsed_statements[0]
    if not isinstance(query, exp.Select):
        raise UnsafeQueryError("Only SELECT queries are allowed.")
    for placeholder in query.find_all(exp.Placeholder):
        name = str(placeholder.this)
        if parameters is None or name not in parameters:
            raise UnsafeQueryError("Every SQL parameter must have a bound value.")

    _validate_identifiers(query)
    _validate_relations(query)
    _validate_columns(query)
    _validate_complexity(query, statement)

    for node in query.walk():
        node_name = node.__class__.__name__
        if node_name in FORBIDDEN_NODE_NAMES or node_name in FORBIDDEN_SPECIAL_NODE_NAMES:
            raise UnsafeQueryError("The query contains a non-read-only or restricted operation.")
        if isinstance(node, exp.Func):
            function_name = node.sql_name().upper()
            if function_name == "ANONYMOUS":
                function_name = str(getattr(node, "name", "")).upper()
            if function_name not in SAFE_FUNCTIONS:
                raise UnsafeQueryError("The query contains a function outside the allowlist.")

    row_limit = settings.query_max_rows
    if max_rows is not None:
        row_limit = min(max_rows, row_limit)
    if row_limit < 1:
        raise ValueError("The maximum row count must be positive.")

    existing_limit = query.args.get("limit")
    if existing_limit is not None:
        expression = existing_limit.args.get("expression")
        if _integer_literal(expression, "LIMIT", parameters) > row_limit:
            raise UnsafeQueryError("The query LIMIT exceeds the configured row cap.")
    else:
        query.limit(row_limit, copy=False)

    offset = query.args.get("offset")
    if offset is not None:
        expression = offset.args.get("expression")
        if _integer_literal(expression, "OFFSET", parameters) > settings.query_max_offset:
            raise UnsafeQueryError("The query OFFSET exceeds the configured cap.")

    normalized = query.sql(dialect="postgres")
    return re.sub(r"%\(([A-Za-z_][A-Za-z0-9_]*)\)s", r":\1", normalized)
