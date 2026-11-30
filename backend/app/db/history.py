"""Conversation persistence using a role limited to conversation tables."""

import hashlib
import hmac
import json
from typing import Any
from uuid import UUID

from sqlalchemy import create_engine, event, text
from sqlalchemy.engine import Engine

from app.config import settings


class ConversationAccessDenied(Exception):
    """Raised when a conversation token is missing or does not match."""


def _token_hash(access_token: str) -> str:
    return hashlib.sha256(access_token.encode("utf-8")).hexdigest()


def _token_matches(stored_hash: str | None, access_token: str | None) -> bool:
    return bool(
        stored_hash
        and access_token
        and hmac.compare_digest(stored_hash, _token_hash(access_token))
    )


def _create_history_engine() -> Engine:
    if settings.history_database_url is None:
        raise RuntimeError("HISTORY_DATABASE_URL is required for conversation history.")
    history_engine = create_engine(
        settings.history_database_url.get_secret_value(),
        pool_pre_ping=True,
        connect_args={
            "options": f"-c statement_timeout={settings.statement_timeout_ms}"
        },
    )

    @event.listens_for(history_engine, "connect")
    def set_statement_timeout(dbapi_connection: object, _: object) -> None:
        cursor = dbapi_connection.cursor()  # type: ignore[attr-defined]
        cursor.execute(f"SET statement_timeout = {settings.statement_timeout_ms}")
        cursor.close()

    return history_engine


def verify_conversation_access(conversation_id: UUID, access_token: str | None) -> bool:
    """Check a bearer capability against the stored, one-way token hash."""
    if not access_token:
        return False
    history_engine = _create_history_engine()
    try:
        with history_engine.connect() as connection:
            stored_hash = connection.execute(
                text("SELECT access_token_hash FROM conversations WHERE id = :id"),
                {"id": conversation_id},
            ).scalar_one_or_none()
        return _token_matches(stored_hash, access_token)
    finally:
        history_engine.dispose()


def append_exchange(
    conversation_id: UUID,
    question: str,
    answer: str,
    metadata: dict[str, Any],
    access_token: str,
) -> None:
    """Persist a user/assistant exchange without granting sales-table writes."""
    history_engine = _create_history_engine()
    serialized_metadata = json.dumps(metadata, default=str)
    token_hash = _token_hash(access_token)
    try:
        with history_engine.begin() as connection:
            connection.execute(
                text(
                    "INSERT INTO conversations (id, access_token_hash) "
                    "VALUES (:id, :token_hash) ON CONFLICT (id) DO NOTHING"
                ),
                {"id": conversation_id, "token_hash": token_hash},
            )
            stored_hash = connection.execute(
                text("SELECT access_token_hash FROM conversations WHERE id = :id"),
                {"id": conversation_id},
            ).scalar_one_or_none()
            if not _token_matches(stored_hash, access_token):
                raise ConversationAccessDenied
            connection.execute(
                text(
                    "INSERT INTO conversation_messages (conversation_id, role, content) "
                    "VALUES (:id, 'user', :content), (:id, 'assistant', :answer)"
                ),
                {"id": conversation_id, "content": question, "answer": answer},
            )
            connection.execute(
                text("UPDATE conversations SET updated_at = now() WHERE id = :id"),
                {"id": conversation_id},
            )
            connection.execute(
                text(
                    "UPDATE conversation_messages SET metadata = CAST(:metadata AS jsonb) "
                    "WHERE id = (SELECT max(id) FROM conversation_messages WHERE conversation_id = :id)"
                ),
                {"metadata": serialized_metadata, "id": conversation_id},
            )
    finally:
        history_engine.dispose()


def get_conversation_messages(
    conversation_id: UUID,
    access_token: str,
    limit: int = 100,
) -> list[dict[str, Any]]:
    """Load messages only after validating their conversation capability token."""
    history_engine = _create_history_engine()
    try:
        with history_engine.connect() as connection:
            stored_hash = connection.execute(
                text("SELECT access_token_hash FROM conversations WHERE id = :id"),
                {"id": conversation_id},
            ).scalar_one_or_none()
            if not _token_matches(stored_hash, access_token):
                raise ConversationAccessDenied
            rows = connection.execute(
                text(
                    "SELECT id, role, content, metadata, created_at "
                    "FROM conversation_messages WHERE conversation_id = :id "
                    "ORDER BY id DESC LIMIT :limit"
                ),
                {"id": conversation_id, "limit": limit},
            ).mappings().all()
        return [
            {
                "id": int(row["id"]),
                "role": row["role"],
                "content": row["content"],
                "metadata": row["metadata"],
                "created_at": row["created_at"],
            }
            for row in reversed(rows)
        ]
    finally:
        history_engine.dispose()
