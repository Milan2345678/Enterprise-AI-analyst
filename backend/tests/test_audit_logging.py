"""Audit records contain only bounded metadata and SQL fingerprints."""

import logging

from app.services.audit import log_analytics_audit, sql_fingerprint


def test_query_audit_logs_fingerprint_and_identifiers_without_sql(caplog):
    sql = "SELECT private_column FROM orders WHERE status = 'completed'"
    caplog.set_level(logging.INFO, logger="app.audit")

    log_analytics_audit(
        request_id="request-fixture",
        conversation_id="conversation-fixture",
        sql=sql,
        validation_outcome="accepted",
        row_count=0,
        latency_ms=0,
    )

    record = caplog.records[-1]
    assert record.sql_fingerprint == sql_fingerprint(sql)
    assert record.request_id == "request-fixture"
    assert record.conversation_id == "conversation-fixture"
    assert record.validation_outcome == "accepted"
    assert record.row_count == 0
    assert "private_column" not in caplog.text
    assert "completed" not in caplog.text
