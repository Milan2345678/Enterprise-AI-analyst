"""Graph routing, retry bounds and Pydantic response checks."""

from uuid import uuid4

from app.agent import graph as agent
from app.schemas.chat import AnalysisDraft, ChatRequest, SQLDraft
from app.services.query_plan import build_sql


def test_graph_runs_all_nodes_and_returns_an_answer(monkeypatch) -> None:
    monkeypatch.setattr(
        agent,
        "generate_sql",
        lambda _question, intent, _feedback=None, plan=None: (
            SQLDraft(sql=build_sql(plan), intent=intent),
            0,
        ),
    )
    monkeypatch.setattr(
        agent,
        "execute_generated_query",
        lambda sql, **_kwargs: (sql, [{"value": 1}, {"value": 2}], False),
    )
    monkeypatch.setattr(
        agent,
        "summarize",
        lambda _question, _sql, _rows, _plan, _truncated=False: (
            AnalysisDraft(answer="The query returned two rows."),
            None,
            0,
        ),
    )

    result = agent.agent_graph.invoke({
        "question": "Show the revenue trend.",
        "conversation_id": str(uuid4()),
        "retries": 0,
        "token_usage": 0,
        "steps": [],
    })

    assert result["answer"] == "The query returned two rows."
    assert result["sql"].endswith("LIMIT 10")
    assert [step["name"] for step in result["steps"]] == [
        "understand",
        "generate_sql",
        "validate_sql",
        "execute_sql",
        "analyze_results",
    ]


def test_graph_caps_database_retries_at_two(monkeypatch) -> None:
    execution_attempts = 0

    def fail_query(_sql: str):
        nonlocal execution_attempts
        execution_attempts += 1
        raise RuntimeError("Unknown column")

    monkeypatch.setattr(
        agent,
        "generate_sql",
        lambda _question, intent, _feedback=None, plan=None: (
            SQLDraft(sql=build_sql(plan), intent=intent),
            0,
        ),
    )
    monkeypatch.setattr(agent, "execute_generated_query", lambda sql, **_kwargs: fail_query(sql))

    result = agent.agent_graph.invoke({
        "question": "Show the revenue trend.",
        "conversation_id": str(uuid4()),
        "retries": 0,
        "token_usage": 0,
        "steps": [],
    })

    assert execution_attempts == 3
    assert result["answer"].startswith("I could not produce a valid read-only result")


def test_run_chat_persists_and_returns_validated_response(monkeypatch) -> None:
    monkeypatch.setattr(
        agent,
        "append_exchange",
        lambda *_args, **_kwargs: None,
    )
    monkeypatch.setattr(
        agent.agent_graph,
        "invoke",
        lambda _state: {
            "conversation_id": str(uuid4()),
            "conversation_token": "fixture-token",
            "request_id": "request-fixture",
            "answer": "Validated response.",
            "sql": "SELECT 1 LIMIT 500",
            "data": [{"value": 1}],
            "truncated": True,
            "chart": None,
            "token_usage": 0,
        },
    )

    response = agent.run_chat(ChatRequest(question="What happened?"))

    assert response.answer == "Validated response."
    assert response.data == [{"value": 1}]
    assert response.truncated is True
    assert response.request_id == "request-fixture"
    assert response.estimated_cost_usd >= 0
