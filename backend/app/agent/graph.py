"""LangGraph SQL analyst with validation and bounded retry edges."""

import logging
import secrets
import time
from collections.abc import Iterator
from typing import Any, Literal, TypedDict
from uuid import UUID, uuid4

from langgraph.graph import END, START, StateGraph

from app.db.history import append_exchange
from app.mcp_server.client import call_local_tool
from app.services.analytics_tools import select_plan_tool
from app.db.queries import execute_generated_query
from app.schemas.chat import AnalysisDraft, ChatRequest, ChatResponse, ChartSpec, QueryPlan
from app.config import settings
from app.services.audit import log_analytics_audit
from app.services.llm import (
    LLMConfigurationError,
    generate_plan,
    generate_sql,
    llm_fallback_used,
    reset_llm_request_context,
    summarize,
)
from app.services.query_plan import check_plan_consistency
from app.services.sql_safety import UnsafeQueryError, validate_and_limit

logger = logging.getLogger(__name__)
MAX_RETRIES = 2
MAX_TOOL_CALL_ITERATIONS = 1


class AgentStep(TypedDict):
    name: str
    message: str


class AgentState(TypedDict, total=False):
    question: str
    conversation_id: str
    conversation_token: str
    intent: str
    plan: dict[str, Any]
    sql: str
    data: list[dict[str, Any]]
    truncated: bool
    answer: str
    chart: dict[str, Any] | None
    retries: int
    token_usage: int
    llm_fallback_used: bool
    error: str | None
    fatal: bool
    analysis_error: str | None
    suggestions: list[str]
    tool_name: str
    tool_iterations: int
    request_id: str
    request_started_at: float
    steps: list[AgentStep]


def _append_step(state: AgentState, name: str, message: str) -> list[AgentStep]:
    return [*state.get("steps", []), {"name": name, "message": message}]


def understand_question(state: AgentState) -> dict[str, Any]:
    """Build a schema-validated interpretation before SQL generation."""
    reset_llm_request_context(state.get("request_id"))
    error_message: str | None = None
    try:
        plan, tokens = generate_plan(state["question"])
    except Exception as error:
        logger.warning("Question interpretation failed; error_type=%s", type(error).__name__)
        plan = QueryPlan(
            intent="needs_clarification",
            notes=[
                str(error)
                if isinstance(error, LLMConfigurationError)
                else "I could not confidently interpret that question. Please clarify the metric and data to analyze."
            ],
        )
        tokens = 0
        error_message = str(error)
    return {
        "intent": plan.intent,
        "plan": plan.model_dump(mode="json"),
        "token_usage": state.get("token_usage", 0) + tokens,
        "llm_fallback_used": llm_fallback_used(),
        "error": error_message,
        "steps": _append_step(
            state,
            "understand",
            "Interpreting the metric, entity, direction, limit, and time period.",
        ),
    }


def generate_sql_node(state: AgentState) -> dict[str, Any]:
    """Generate a structured SQL draft or return a bounded, explicit error."""
    try:
        draft, tokens = generate_sql(
            state["question"],
            state.get("intent", ""),
            state.get("error"),
            QueryPlan.model_validate(state["plan"]),
        )
        return {
            "sql": draft.sql,
            "intent": draft.intent,
            "error": None,
            "fatal": False,
            "token_usage": state.get("token_usage", 0) + tokens,
            "llm_fallback_used": llm_fallback_used(),
            "steps": _append_step(state, "generate_sql", "Generating a schema-aware SQL query."),
        }
    except LLMConfigurationError as error:
        return {
            "sql": "",
            "error": str(error),
            "fatal": True,
            "retries": MAX_RETRIES + 1,
            "steps": _append_step(state, "generate_sql", "Model configuration is incomplete."),
        }
    except Exception as error:
        logger.warning("SQL generation failed; error_type=%s", type(error).__name__)
        return {
            "sql": "",
            "error": "SQL generation failed. Review model settings and try again.",
            "retries": state.get("retries", 0) + 1,
            "steps": _append_step(state, "generate_sql", "The model response needs another attempt."),
        }


def execute_tool_node(state: AgentState) -> dict[str, Any]:
    """Run one plan-derived allowlisted operation through the read-only executor."""
    plan = QueryPlan.model_validate(state["plan"])
    selected = select_plan_tool(plan)
    if selected is None or state.get("tool_iterations", 0) >= MAX_TOOL_CALL_ITERATIONS:
        return {
            "error": "No bounded analytics tool matches this plan.",
            "tool_iterations": state.get("tool_iterations", 0),
            "steps": _append_step(state, "tool_call", "Using the validated SQL path for this question."),
        }
    tool_name, arguments = selected
    try:
        started = time.perf_counter()
        if tool_name == "get_campaign_performance":
            arguments["include_query"] = True
        result = call_local_tool(tool_name, arguments)
        if not isinstance(result, dict):
            raise TypeError("The MCP tool returned an invalid response shape.")
        sql = result.get("sql")
        rows = result.get("rows")
        truncated = result.get("truncated")
        if not isinstance(sql, str) or not isinstance(rows, list) or not isinstance(truncated, bool):
            raise TypeError("The MCP tool response failed its contract.")
        log_analytics_audit(
            request_id=state.get("request_id", "unknown"),
            conversation_id=state.get("conversation_id", "unknown"),
            sql=sql,
            validation_outcome="executed",
            row_count=len(rows),
            latency_ms=round((time.perf_counter() - started) * 1000, 2),
            tool_name=tool_name,
        )
        return {
            "tool_name": tool_name,
            "tool_iterations": state.get("tool_iterations", 0) + 1,
            "sql": sql,
            "data": rows,
            "truncated": truncated,
            "error": None,
            "steps": _append_step(
                state,
                "tool_call",
                f"Ran the bounded {tool_name.replace('_', ' ')} operation.",
            ),
        }
    except Exception as error:
        logger.warning(
            "Allowlisted analytics tool failed; tool=%s error_type=%s",
            tool_name,
            type(error).__name__,
        )
        log_analytics_audit(
            request_id=state.get("request_id", "unknown"),
            conversation_id=state.get("conversation_id", "unknown"),
            sql="",
            validation_outcome="tool_failed",
            row_count=0,
            latency_ms=round((time.perf_counter() - started) * 1000, 2),
            tool_name=tool_name,
        )
        return {
            "tool_name": tool_name,
            "tool_iterations": state.get("tool_iterations", 0) + 1,
            "error": "The bounded analytics operation could not complete; trying validated SQL.",
            "steps": _append_step(
                state,
                "tool_call",
                "The analytics operation could not complete; switching to validated SQL.",
            ),
        }


def validate_sql_node(state: AgentState) -> dict[str, Any]:
    """Check plan consistency, enforce SELECT-only rules, and apply the result cap."""
    if not state.get("sql"):
        return {
            "steps": _append_step(state, "validate_sql", "Checking the generated query."),
        }
    try:
        safe_sql = validate_and_limit(state["sql"])
        plan = QueryPlan.model_validate(state["plan"])
        mismatches = check_plan_consistency(safe_sql, plan)
        if mismatches:
            raise UnsafeQueryError("; ".join(mismatches))
        log_analytics_audit(
            request_id=state.get("request_id", "unknown"),
            conversation_id=state.get("conversation_id", "unknown"),
            sql=safe_sql,
            validation_outcome="accepted",
            row_count=0,
            latency_ms=0,
        )
        return {
            "sql": safe_sql,
            "error": None,
            "steps": _append_step(
                state,
                "validate_sql",
                "Query matches the interpretation and is a bounded read-only SELECT.",
            ),
        }
    except UnsafeQueryError as error:
        log_analytics_audit(
            request_id=state.get("request_id", "unknown"),
            conversation_id=state.get("conversation_id", "unknown"),
            sql=state["sql"],
            validation_outcome="rejected",
            row_count=0,
            latency_ms=0,
        )
        return {
            "error": str(error),
            "retries": state.get("retries", 0) + 1,
            "steps": _append_step(
                state,
                "validate_sql",
                f"Query did not match the plan or read-only policy: {error}",
            ),
        }


def execute_sql_node(state: AgentState) -> dict[str, Any]:
    """Execute the validated query through the read-only PostgreSQL engine."""
    try:
        started = time.perf_counter()
        safe_sql, rows, truncated = execute_generated_query(
            state["sql"],
            cache_context=state.get("plan", {}),
        )
        log_analytics_audit(
            request_id=state.get("request_id", "unknown"),
            conversation_id=state.get("conversation_id", "unknown"),
            sql=safe_sql,
            validation_outcome="executed",
            row_count=len(rows),
            latency_ms=round((time.perf_counter() - started) * 1000, 2),
        )
        return {
            "sql": safe_sql,
            "data": rows,
            "truncated": truncated,
            "error": None,
            "steps": _append_step(state, "execute_sql", f"Query returned {len(rows)} rows."),
        }
    except Exception as error:
        log_analytics_audit(
            request_id=state.get("request_id", "unknown"),
            conversation_id=state.get("conversation_id", "unknown"),
            sql=state.get("sql", ""),
            validation_outcome="execution_failed",
            row_count=0,
            latency_ms=round((time.perf_counter() - started) * 1000, 2),
        )
        logger.warning("Read-only analyst query failed; error_type=%s", type(error).__name__)
        return {
            "error": "The database rejected the query. Review the question and schema, then retry.",
            "retries": state.get("retries", 0) + 1,
            "steps": _append_step(state, "execute_sql", "The database rejected the query; revising it."),
        }


def analyze_results(state: AgentState) -> dict[str, Any]:
    """Produce a validated summary and a chart spec based on returned rows."""
    if state.get("fatal"):
        answer = AnalysisDraft(answer=state.get("error") or "The analyst is not configured.")
        return {
            "answer": answer.answer,
            "chart": None,
            "steps": _append_step(state, "analyze_results", "Explaining the model configuration issue."),
        }
    if state.get("error"):
        answer = AnalysisDraft(
            answer=(
                "I could not produce a valid read-only result after two retries. "
                "Please check the question or database connection, then try again."
            )
        )
        return {
            "answer": answer.answer,
            "chart": None,
            "steps": _append_step(state, "analyze_results", "Explaining why the query could not run."),
        }
    try:
        draft, chart, tokens = summarize(
            state["question"],
            state.get("sql", ""),
            state.get("data", []),
            QueryPlan.model_validate(state["plan"]),
            state.get("truncated", False),
        )
        return {
            "answer": draft.answer,
            "chart": chart.model_dump(mode="json") if chart else None,
            "token_usage": state.get("token_usage", 0) + tokens,
            "llm_fallback_used": llm_fallback_used(),
            "steps": _append_step(state, "analyze_results", "Summarizing the returned evidence."),
        }
    except Exception as error:
        logger.warning("Result analysis failed; error_type=%s", type(error).__name__)
        answer = AnalysisDraft(
            answer=(
                "The query ran, but I could not validate a written summary. "
                "The returned rows and SQL are available below."
            )
        )
        return {
            "answer": answer.answer,
            "chart": None,
            "analysis_error": "The answer model returned invalid output.",
            "steps": _append_step(state, "analyze_results", "Showing query results without an unsupported summary."),
        }


def clarify_question(state: AgentState) -> dict[str, Any]:
    """Decline unsupported questions or ask for the missing analytics detail."""
    plan = QueryPlan.model_validate(state["plan"])
    if plan.intent == "unsupported":
        answer = (
            "I can answer read-only questions about sales, products, categories, customers, "
            "orders, and campaign performance. Try one of these:"
        )
        suggestions = [
            "Which products had the lowest revenue in the last 30 days?",
            "Show campaign ROAS for the last month.",
            "Compare daily revenue this month with last month.",
            "Which categories sold the most units?",
        ]
    else:
        answer = plan.notes[0] if plan.notes else "Could you clarify the metric, entity, or time period?"
        suggestions = []
    return {
        "answer": answer,
        "sql": "",
        "data": [],
        "chart": None,
        "suggestions": suggestions,
        "error": None,
        "steps": _append_step(state, "clarify", "No query was run; requesting a clearer analytics question."),
    }


def _after_understand(state: AgentState) -> Literal["clarify", "generate_sql", "execute_tool"]:
    plan = QueryPlan.model_validate(state["plan"])
    if plan.intent in ("unsupported", "needs_clarification"):
        return "clarify"
    return "execute_tool" if select_plan_tool(plan) is not None else "generate_sql"


def _after_tool(state: AgentState) -> Literal["analyze", "generate_sql"]:
    return "generate_sql" if state.get("error") else "analyze"


def _should_retry(state: AgentState) -> Literal["retry", "done"]:
    if state.get("fatal"):
        return "done"
    if state.get("error") and state.get("retries", 0) <= MAX_RETRIES:
        return "retry"
    return "done"


def _after_validation(state: AgentState) -> Literal["execute", "retry", "analyze"]:
    if not state.get("error"):
        return "execute"
    if state.get("fatal") or state.get("retries", 0) > MAX_RETRIES:
        return "analyze"
    return "retry"


def _after_execution(state: AgentState) -> Literal["retry", "analyze"]:
    return "retry" if _should_retry(state) == "retry" else "analyze"


def build_agent_graph():
    """Construct and compile the analyst's retry-aware state graph."""
    graph = StateGraph(AgentState)
    graph.add_node("understand", understand_question)
    graph.add_node("execute_tool", execute_tool_node)
    graph.add_node("generate_sql", generate_sql_node)
    graph.add_node("validate_sql", validate_sql_node)
    graph.add_node("execute_sql", execute_sql_node)
    graph.add_node("analyze_results", analyze_results)
    graph.add_node("clarify", clarify_question)

    graph.add_edge(START, "understand")
    graph.add_conditional_edges(
        "understand",
        _after_understand,
        {
            "clarify": "clarify",
            "generate_sql": "generate_sql",
            "execute_tool": "execute_tool",
        },
    )
    graph.add_conditional_edges(
        "execute_tool",
        _after_tool,
        {"analyze": "analyze_results", "generate_sql": "generate_sql"},
    )
    graph.add_edge("generate_sql", "validate_sql")
    graph.add_conditional_edges(
        "validate_sql",
        _after_validation,
        {"execute": "execute_sql", "retry": "generate_sql", "analyze": "analyze_results"},
    )
    graph.add_conditional_edges(
        "execute_sql",
        _after_execution,
        {"retry": "generate_sql", "analyze": "analyze_results"},
    )
    graph.add_edge("analyze_results", END)
    graph.add_edge("clarify", END)
    return graph.compile()


agent_graph = build_agent_graph()


def _response(state: AgentState) -> ChatResponse:
    chart_payload = state.get("chart")
    chart = ChartSpec.model_validate(chart_payload) if chart_payload else None
    plan_payload = state.get("plan")
    plan = QueryPlan.model_validate(plan_payload) if plan_payload else None
    interpretation = _format_interpretation(plan) if plan else None
    return ChatResponse(
        conversation_id=UUID(state["conversation_id"]),
        conversation_token=state.get("conversation_token"),
        answer=state.get("answer", ""),
        sql=state.get("sql") or None,
        data=state.get("data") if state.get("data") else None,
        truncated=state.get("truncated", False),
        chart=chart,
        token_usage=state.get("token_usage", 0),
        request_id=state.get("request_id"),
        estimated_cost_usd=round(
            state.get("token_usage", 0) / 1000 * settings.llm_estimated_cost_per_1k_tokens,
            8,
        ),
        llm_fallback_used=state.get("llm_fallback_used", llm_fallback_used()),
        plan=plan,
        interpretation=interpretation,
        needs_clarification=bool(plan and plan.intent in ("unsupported", "needs_clarification")),
        suggestions=state.get("suggestions", []),
    )


def _format_interpretation(plan: QueryPlan) -> str:
    if plan.intent in ("unsupported", "needs_clarification"):
        return "Interpreted as: clarification needed"
    if plan.intent == "explain_change":
        return f"Interpreted as: explain {plan.metric or 'performance'} changes, {plan.time_window.label if plan.time_window else 'selected period'}"
    label = plan.metric or "performance"
    if plan.intent == "ranking":
        direction = "lowest" if plan.direction == "asc" else "highest"
        entity = plan.dimension + ("es" if plan.dimension.endswith("y") else "s")
        # "categories" is the natural plural; preserve words such as products.
        if plan.dimension == "category":
            entity = "categories"
        return (
            f"Interpreted as: {direction} {plan.limit} {entity} by {label}, "
            f"{plan.time_window.label if plan.time_window else 'selected period'}"
        )
    return (
        f"Interpreted as: {plan.intent} {label} by {plan.dimension}, "
        f"{plan.time_window.label if plan.time_window else 'selected period'}"
    )


def _initial_state(
    request: ChatRequest,
    conversation_token: str | None = None,
    request_id: str | None = None,
) -> AgentState:
    resolved_request_id = request_id or str(uuid4())
    reset_llm_request_context(resolved_request_id)
    return {
        "question": request.question,
        "conversation_id": str(request.conversation_id or uuid4()),
        "request_id": resolved_request_id,
        "request_started_at": time.perf_counter(),
        "conversation_token": conversation_token or secrets.token_urlsafe(32),
        "retries": 0,
        "token_usage": 0,
        "tool_iterations": 0,
        "steps": [],
    }


def _persist(request: ChatRequest, response: ChatResponse) -> None:
    append_exchange(
        response.conversation_id,
        request.question,
        response.answer,
        {
            "sql": response.sql,
            "data": response.data,
            "chart": response.chart.model_dump(mode="json") if response.chart else None,
            "token_usage": response.token_usage,
            "llm_fallback_used": response.llm_fallback_used,
            "request_id": response.request_id,
            "estimated_cost_usd": response.estimated_cost_usd,
            "plan": response.plan.model_dump(mode="json") if response.plan else None,
            "interpretation": response.interpretation,
            "truncated": response.truncated,
        },
        response.conversation_token,
    )


def _log_completion(
    state: AgentState,
    response: ChatResponse,
    started_at: float,
) -> None:
    logger.info(
        "Analyst request completed",
        extra={
            "request_id": response.request_id,
            "conversation_id": str(response.conversation_id),
            "duration_ms": round((time.perf_counter() - started_at) * 1000, 2),
            "token_usage": response.token_usage,
            "estimated_cost_usd": response.estimated_cost_usd,
            "failure_type": "analysis" if state.get("analysis_error") else None,
        },
    )


def run_chat(
    request: ChatRequest,
    conversation_token: str | None = None,
    request_id: str | None = None,
) -> ChatResponse:
    """Run one complete graph and persist its result."""
    initial = _initial_state(request, conversation_token, request_id)
    final_state = agent_graph.invoke(initial)
    response = _response(final_state)
    _persist(request, response)
    _log_completion(final_state, response, initial["request_started_at"])
    return response


def stream_chat(
    request: ChatRequest,
    conversation_token: str | None = None,
    request_id: str | None = None,
) -> Iterator[tuple[str, dict[str, Any]]]:
    """Yield visible graph steps followed by a validated result event."""
    state = _initial_state(request, conversation_token, request_id)
    node_messages = {
        "understand": "Understanding the retail question.",
        "clarify": "Clarifying the request without running a query.",
        "generate_sql": "Generating SQL...",
        "execute_tool": "Running an allowlisted analytics operation...",
        "validate_sql": "Checking query safety...",
        "execute_sql": "Running the read-only query...",
        "analyze_results": "Analyzing the returned evidence...",
    }
    for update in agent_graph.stream(state, stream_mode="updates"):
        for node_name, node_state in update.items():
            state.update(node_state)
            step = {
                "name": node_name,
                "message": (
                    node_state.get("steps", [{}])[-1].get("message")
                    if node_state.get("steps")
                    else node_messages.get(node_name, "Working...")
                ),
            }
            yield "step", step

    response = _response(state)
    _persist(request, response)
    _log_completion(state, response, state["request_started_at"])
    yield "result", response.model_dump(mode="json")
