"""Conversation capability-token verification tests."""

from app.db.history import _token_hash, _token_matches


def test_conversation_token_is_compared_as_a_hash() -> None:
    token = "random-capability-token"
    stored_hash = _token_hash(token)

    assert stored_hash != token
    assert _token_matches(stored_hash, token)
    assert not _token_matches(stored_hash, "different-token")
    assert not _token_matches(None, token)
    assert not _token_matches(stored_hash, None)
