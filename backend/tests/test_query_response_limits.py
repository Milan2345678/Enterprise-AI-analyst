"""Tests for bounded database result payloads."""

from app.db import queries


def test_bounded_rows_truncates_cells_and_reports_it(monkeypatch) -> None:
    monkeypatch.setattr(queries.settings, "query_max_cell_length", 8)

    rows, truncated = queries._bounded_rows([{"name": "a very long product name"}])

    assert rows == [{"name": "a very …"}]
    assert truncated is True


def test_bounded_rows_caps_total_serialized_bytes(monkeypatch) -> None:
    monkeypatch.setattr(queries.settings, "query_max_result_bytes", 22)

    rows, truncated = queries._bounded_rows(
        [{"name": "first"}, {"name": "second"}]
    )

    assert rows == [{"name": "first"}]
    assert truncated is True


def test_bounded_rows_flags_server_row_cap(monkeypatch) -> None:
    monkeypatch.setattr(queries.settings, "query_max_rows", 2)

    rows, truncated = queries._bounded_rows([{"value": 1}, {"value": 2}])

    assert len(rows) == 2
    assert truncated is True
