"""Read-only PostgreSQL connection management."""

from collections.abc import Iterator

from sqlalchemy import create_engine, event
from sqlalchemy.engine import Connection, Engine

from app.config import settings


def create_database_engine() -> Engine:
    """Create the configured SQLAlchemy engine with a server-side timeout."""
    engine = create_engine(
        settings.database_url.get_secret_value(),
        pool_pre_ping=True,
        connect_args={
            "options": f"-c statement_timeout={settings.statement_timeout_ms}"
        },
    )

    @event.listens_for(engine, "connect")
    def set_read_only(dbapi_connection: object, _: object) -> None:
        """Make every pooled transaction read-only as a second safety layer."""
        cursor = dbapi_connection.cursor()  # type: ignore[attr-defined]
        cursor.execute(f"SET statement_timeout = {settings.statement_timeout_ms}")
        cursor.execute("SET default_transaction_read_only = on")
        cursor.close()

    return engine


engine = create_database_engine()


def get_connection() -> Iterator[Connection]:
    """Yield a pooled connection for one API request."""
    with engine.connect() as connection:
        yield connection
