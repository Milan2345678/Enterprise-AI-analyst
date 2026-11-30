"""Structured, non-sensitive audit events for analytics execution."""

import hashlib
import logging

logger = logging.getLogger("app.audit")


def sql_fingerprint(sql: str) -> str:
    """Return a stable one-way identifier without recording the query text."""
    return hashlib.sha256(sql.encode("utf-8")).hexdigest()


def log_analytics_audit(
    *,
    request_id: str,
    conversation_id: str,
    sql: str,
    validation_outcome: str,
    row_count: int,
    latency_ms: float,
    tool_name: str | None = None,
) -> None:
    """Log the minimum execution metadata needed for operational audits."""
    logger.info(
        "Analytics operation audit",
        extra={
            "request_id": request_id,
            "conversation_id": conversation_id,
            "tool_name": tool_name,
            "sql_fingerprint": sql_fingerprint(sql),
            "validation_outcome": validation_outcome,
            "row_count": row_count,
            "latency_ms": latency_ms,
        },
    )
