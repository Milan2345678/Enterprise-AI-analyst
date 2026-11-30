"""Seed safety policy tests."""

import pytest

from app.config import settings
from app.db import seed


def test_seed_off_does_not_require_admin_credentials_or_connect(monkeypatch) -> None:
    monkeypatch.setattr(settings, "seed_mode", "off")
    monkeypatch.setattr(settings, "database_admin_url", None)
    monkeypatch.setattr(
        seed,
        "create_engine",
        lambda *_args, **_kwargs: pytest.fail("Seed-off mode must not connect."),
    )

    assert seed.seed_database() is False


def test_seed_only_targets_the_explicit_demo_database() -> None:
    assert seed._validate_seed_target(
        "postgresql://admin@localhost/retail_analytics",
        "if_empty",
        "retail_analytics",
        False,
    )
    with pytest.raises(RuntimeError, match="does not match"):
        seed._validate_seed_target(
            "postgresql://admin@localhost/customer_data",
            "if_empty",
            "retail_analytics",
            False,
        )


def test_demo_reset_requires_explicit_opt_in_and_preserves_history_tables() -> None:
    with pytest.raises(RuntimeError, match="ALLOW_DEMO_RESET=true"):
        seed._validate_seed_target(
            "postgresql://admin@localhost/retail_analytics",
            "reset",
            "retail_analytics",
            False,
        )
    assert "conversation_messages" not in seed.RESET_DEMO_SQL.lower()
    assert "conversations" not in seed.RESET_DEMO_SQL.lower()
