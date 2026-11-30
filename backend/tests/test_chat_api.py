"""Chat endpoint validation and response contracts."""

from uuid import uuid4

from fastapi.testclient import TestClient

import app.main as main
from app.main import app
from app.routers import chat
from app.schemas.chat import ChatResponse
from app.services.query_plan import parse_question
from app.services.rate_limit import SlidingWindowRateLimiter

client = TestClient(app)


def test_chat_endpoint_returns_structured_answer(monkeypatch) -> None:
    plan = parse_question("Which products had the lowest revenue in the last 30 days?")
    expected = ChatResponse(
        conversation_id=uuid4(),
        conversation_token="fixture-token",
        answer="Revenue was led by the returned product rows.",
        sql="SELECT name FROM products LIMIT 500",
        data=[{"name": "Stoneware mug"}],
        plan=plan,
        interpretation="Interpreted as: lowest 10 products by revenue, last 30 days",
    )
    monkeypatch.setattr(
        chat,
        "run_chat",
        lambda _request, access_token, _request_id: expected.model_copy(
            update={"conversation_token": access_token}
        ),
    )

    response = client.post("/api/chat", json={"question": "Which products lead sales?"})

    assert response.status_code == 200
    assert response.json()["answer"] == expected.answer
    assert response.json()["sql"].startswith("SELECT")
    assert response.json()["plan"]["direction"] == "asc"
    assert "lowest 10 products" in response.json()["interpretation"]
    assert response.json()["conversation_token"]


def test_chat_rate_limit_is_applied_and_returns_retry_after(monkeypatch) -> None:
    monkeypatch.setattr(main, "rate_limiter", SlidingWindowRateLimiter(limit=1))
    monkeypatch.setattr(
        chat,
        "run_chat",
        lambda _request, access_token, _request_id: ChatResponse(
            conversation_id=uuid4(),
            conversation_token=access_token,
            answer="A grounded response.",
        ),
    )

    first = client.post("/api/chat", json={"question": "Summarize sales."})
    limited = client.post("/api/chat", json={"question": "Summarize sales again."})

    assert first.status_code == 200
    assert limited.status_code == 429
    assert limited.headers["retry-after"]
    assert "X-Content-Type-Options" in limited.headers


def test_cors_is_restricted_to_configured_origin() -> None:
    allowed = client.get("/", headers={"Origin": "http://localhost:5173"})
    denied = client.get("/", headers={"Origin": "https://untrusted.example"})

    assert allowed.headers["access-control-allow-origin"] == "http://localhost:5173"
    assert "access-control-allow-origin" not in denied.headers


def test_chat_rejects_empty_or_oversized_questions() -> None:
    assert client.post("/api/chat", json={"question": ""}).status_code == 422
    assert client.post("/api/chat", json={"question": "q" * 2001}).status_code == 422


def test_sse_endpoint_streams_steps_and_result(monkeypatch) -> None:
    expected = ChatResponse(
        conversation_id=uuid4(),
        conversation_token="fixture-token",
        answer="A streamed answer.",
    )
    monkeypatch.setattr(
        chat,
        "stream_chat",
        lambda _request, access_token, _request_id: iter([
            ("step", {"name": "generate_sql", "message": "Generating SQL..."}),
            (
                "result",
                expected.model_copy(update={"conversation_token": access_token}).model_dump(mode="json"),
            ),
        ]),
    )

    response = client.post("/api/chat/stream", json={"question": "Summarize sales."})

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    assert "event: step" in response.text
    assert "event: result" in response.text
    assert "A streamed answer." in response.text
    assert "conversation_token" in response.text


def test_conversation_history_endpoint_returns_stored_messages(monkeypatch) -> None:
    conversation_id = uuid4()
    observed_tokens = []
    monkeypatch.setattr(
        chat,
        "get_conversation_messages",
        lambda _conversation_id, access_token: observed_tokens.append(access_token)
        or [{
            "id": 8,
            "role": "assistant",
            "content": "The answer.",
            "metadata": {},
            "created_at": "2026-10-01T10:00:00Z",
        }],
    )

    response = client.get(
        f"/api/conversations/{conversation_id}",
        headers={"Authorization": "Bearer capability-token"},
    )

    assert response.status_code == 200
    assert response.json()[0]["content"] == "The answer."
    assert observed_tokens == ["capability-token"]


def test_conversation_history_rejects_missing_or_invalid_tokens(monkeypatch) -> None:
    from app.db.history import ConversationAccessDenied

    conversation_id = uuid4()
    monkeypatch.setattr(
        chat,
        "get_conversation_messages",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(ConversationAccessDenied()),
    )

    assert client.get(f"/api/conversations/{conversation_id}").status_code == 404
    invalid = client.get(
        f"/api/conversations/{conversation_id}",
        headers={"Authorization": "Bearer wrong-token"},
    )
    assert invalid.status_code == 404


def test_existing_chat_requires_the_conversation_token(monkeypatch) -> None:
    conversation_id = uuid4()
    monkeypatch.setattr(chat, "verify_conversation_access", lambda _id, token: token == "valid-token")
    monkeypatch.setattr(
        chat,
        "run_chat",
        lambda _request, access_token, _request_id: ChatResponse(
            conversation_id=conversation_id,
            conversation_token=access_token,
            answer="Continued.",
        ),
    )
    body = {"question": "Continue analysis.", "conversation_id": str(conversation_id)}

    assert client.post("/api/chat", json=body).status_code == 404
    assert client.post(
        "/api/chat",
        json=body,
        headers={"Authorization": "Bearer invalid-token"},
    ).status_code == 404
    allowed = client.post(
        "/api/chat",
        json=body,
        headers={"Authorization": "Bearer valid-token"},
    )
    assert allowed.status_code == 200
