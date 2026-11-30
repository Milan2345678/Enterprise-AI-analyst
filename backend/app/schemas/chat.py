"""Pydantic contracts shared by the chat API and agent."""

from datetime import date
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class ChatRequest(BaseModel):
    """A user question and its optional conversation identifier."""

    question: str = Field(min_length=1, max_length=2000)
    conversation_id: UUID | None = None


class TimeWindow(BaseModel):
    """Resolved, half-open calendar-date interval used in SQL and summaries."""

    model_config = ConfigDict(extra="forbid")

    label: str = Field(min_length=1, max_length=80)
    start_date: date
    end_date: date
    source: Literal["relative", "explicit"] = "relative"

    @model_validator(mode="after")
    def validate_bounds(self) -> "TimeWindow":
        if self.end_date <= self.start_date:
            raise ValueError("time window end_date must be after start_date")
        return self


class QueryPlan(BaseModel):
    """Constrained interpretation of a business question."""

    model_config = ConfigDict(extra="forbid")

    intent: Literal[
        "ranking", "aggregate", "trend", "comparison",
        "explain_change", "unsupported", "needs_clarification",
    ]
    metric: Literal[
        "revenue", "orders", "units", "spend", "clicks", "impressions", "roas", "aov"
    ] | None = None
    dimension: Literal["product", "category", "campaign", "customer", "date", "none"] = "none"
    direction: Literal["desc", "asc"] = "desc"
    limit: int = Field(default=10, ge=1, le=50)
    time_window: TimeWindow | None = None
    comparison_window: TimeWindow | None = None
    min_threshold: float | None = Field(default=None, ge=0)
    include_zero_sales: bool = False
    notes: list[str] = Field(default_factory=list, max_length=8)

    @field_validator("limit", mode="before")
    @classmethod
    def clamp_limit(cls, value: object) -> object:
        if isinstance(value, bool):
            return value
        if isinstance(value, (int, float)):
            return max(1, min(int(value), 50))
        return value

    @model_validator(mode="after")
    def supported_plan_has_metric_and_period(self) -> "QueryPlan":
        if self.intent in ("ranking", "aggregate", "trend", "comparison", "explain_change"):
            if self.metric is None or self.time_window is None:
                raise ValueError("supported query plans require a metric and resolved time window")
        return self


class ChartSeries(BaseModel):
    """One chart series and its source field."""

    name: str
    key: str


class ChartSpec(BaseModel):
    """A small, data-backed chart description for the frontend."""

    type: Literal["line", "bar"]
    title: str
    x_key: str
    series: list[ChartSeries]
    data: list[dict[str, str | int | float]]
    x_axis_label: str = ""
    y_axis_label: str = ""
    value_format: Literal["currency", "count", "ratio"] = "count"
    sort_order: Literal["asc", "desc"] = "asc"


class ChatResponse(BaseModel):
    """Structured answer returned by synchronous and streaming chat."""

    conversation_id: UUID
    conversation_token: str
    answer: str
    sql: str | None = None
    data: list[dict[str, object]] | None = None
    truncated: bool = False
    chart: ChartSpec | None = None
    token_usage: int = 0
    estimated_cost_usd: float = Field(default=0, ge=0)
    request_id: str | None = None
    llm_fallback_used: bool = False
    plan: QueryPlan | None = None
    interpretation: str | None = None
    needs_clarification: bool = False
    suggestions: list[str] = Field(default_factory=list)


class SQLDraft(BaseModel):
    """Validated SQL generation result from the model."""

    model_config = ConfigDict(extra="forbid")

    sql: str = Field(min_length=1, max_length=12000)
    intent: str = Field(min_length=1, max_length=300)


class AnalysisDraft(BaseModel):
    """Validated natural-language analysis from the model."""

    model_config = ConfigDict(extra="forbid")

    answer: str = Field(min_length=1, max_length=5000)
