"""Frozen Pydantic v2 data contracts for ChatBI SQL Workbench.

Phase 0 frozen contract — all Phase 1 packages (A/B/C/D) must keep field names,
types, and Literal enums strictly aligned with this module and `web/src/types/api.ts`.
"""

from __future__ import annotations

import json
from typing import Any, Literal

from pydantic import BaseModel, Field

# ---------------------------------------------------------------------------
# Literal / Enum Type Aliases
# ---------------------------------------------------------------------------

RiskLevel = Literal["safe", "low", "medium", "high", "blocked"]
QueryStrategy = Literal["naive", "pruned", "full"]
AttemptStatus = Literal["success", "guard_blocked", "execution_error", "llm_error"]
QueryStatus = Literal["success", "refused", "error"]
ChartType = Literal["kpi", "bar", "line", "pie", "table"]

SseEventType = Literal[
    "schema_pruned",
    "sql_generated",
    "guard_checked",
    "correction_retry",
    "query_executed",
    "chart_ready",
    "answer_delta",
    "done",
    "error",
]

EvalCategory = Literal[
    "aggregation",
    "multi_join",
    "time_series",
    "window_funnel",
    "security_refusal",
]
EvalStrategy = Literal["naive", "pruned", "full"]
EvalDifficulty = Literal["easy", "medium", "hard"]
EvalRunStatus = Literal["pending", "running", "completed", "failed"]
HealthStatus = Literal["ok", "degraded"]

SSE_EVENT_TYPES: tuple[str, ...] = (
    "schema_pruned",
    "sql_generated",
    "guard_checked",
    "correction_retry",
    "query_executed",
    "chart_ready",
    "answer_delta",
    "done",
    "error",
)

EVAL_CATEGORIES: tuple[str, ...] = (
    "aggregation",
    "multi_join",
    "time_series",
    "window_funnel",
    "security_refusal",
)

EVAL_STRATEGIES: tuple[str, ...] = ("naive", "pruned", "full")


# ---------------------------------------------------------------------------
# Schema Metadata Models
# ---------------------------------------------------------------------------


class ColumnInfo(BaseModel):
    name: str
    data_type: str
    nullable: bool = True
    primary_key: bool = False
    description: str = ""
    sample_values: list[str] = Field(default_factory=list)


class ForeignKeyInfo(BaseModel):
    column: str
    ref_table: str
    ref_column: str


class TableSchema(BaseModel):
    name: str
    description: str = ""
    row_count: int = Field(default=0, ge=0)
    columns: list[ColumnInfo] = Field(default_factory=list)
    foreign_keys: list[ForeignKeyInfo] = Field(default_factory=list)
    ddl: str = ""


class DatabaseSchemaResponse(BaseModel):
    database_name: str
    dialect: str = "sqlite"
    table_count: int = Field(..., ge=0)
    total_rows: int = Field(..., ge=0)
    tables: list[TableSchema] = Field(default_factory=list)


class SchemaPruningTrace(BaseModel):
    total_tables: int = Field(..., ge=0)
    selected_tables: list[str] = Field(default_factory=list)
    table_scores: dict[str, float] = Field(default_factory=dict)
    tokens_full: int = Field(..., ge=0)
    tokens_pruned: int = Field(..., ge=0)
    token_saved_pct: float = Field(..., ge=0.0, le=100.0)


# ---------------------------------------------------------------------------
# SQL Security Guard Models
# ---------------------------------------------------------------------------


class GuardVerdict(BaseModel):
    allowed: bool
    risk_level: RiskLevel
    blocked_reason: str | None = None
    detected_statements: list[str] = Field(default_factory=list)
    rewritten_sql: str | None = None
    limit_applied: bool = False


# ---------------------------------------------------------------------------
# Text-to-SQL Query & Self-Correction Models
# ---------------------------------------------------------------------------


class QueryRequest(BaseModel):
    question: str = Field(..., min_length=1, max_length=2000)
    strategy: QueryStrategy = "full"
    max_retries: int = Field(default=3, ge=0, le=5)
    byok_api_key: str | None = None
    byok_base_url: str | None = None
    byok_model: str | None = None


class CorrectionAttempt(BaseModel):
    attempt: int = Field(..., ge=1)
    sql: str
    guard_verdict: GuardVerdict
    status: AttemptStatus
    error_message: str | None = None
    reflection: str | None = None
    latency_ms: float = Field(default=0.0, ge=0.0)


class ChartSpec(BaseModel):
    chart_type: ChartType
    title: str
    x_key: str | None = None
    y_keys: list[str] = Field(default_factory=list)
    series_label: str | None = None
    reason: str = ""


class QueryResultData(BaseModel):
    columns: list[str] = Field(default_factory=list)
    rows: list[dict[str, Any]] = Field(default_factory=list)
    row_count: int = Field(..., ge=0)
    truncated: bool = False
    execution_ms: float = Field(default=0.0, ge=0.0)


class QueryResponse(BaseModel):
    query_id: str
    question: str
    strategy: QueryStrategy
    status: QueryStatus
    sql: str | None = None
    guard_verdict: GuardVerdict | None = None
    pruning_trace: SchemaPruningTrace | None = None
    attempts: list[CorrectionAttempt] = Field(default_factory=list)
    result: QueryResultData | None = None
    chart: ChartSpec | None = None
    answer: str = ""
    error_message: str | None = None
    total_latency_ms: float = Field(default=0.0, ge=0.0)
    used_mock_llm: bool = False


# ---------------------------------------------------------------------------
# POST SSE Event Model
# ---------------------------------------------------------------------------


class SseEvent(BaseModel):
    event: SseEventType
    data: dict[str, Any] = Field(default_factory=dict)
    timestamp_ms: int | None = None

    def format_sse(self) -> str:
        """Serialize this event into wire-format Server-Sent Events frame."""
        payload = json.dumps(self.data, ensure_ascii=False)
        return f"event: {self.event}\ndata: {payload}\n\n"


# ---------------------------------------------------------------------------
# SQL Sandbox Playground Models
# ---------------------------------------------------------------------------


class SandboxExecuteRequest(BaseModel):
    sql: str = Field(..., min_length=1, max_length=10000)
    max_rows: int = Field(default=200, ge=1, le=1000)


class SandboxExecuteResponse(BaseModel):
    sql: str
    guard_verdict: GuardVerdict
    result: QueryResultData | None = None
    error_message: str | None = None


# ---------------------------------------------------------------------------
# Eval Benchmark Models
# ---------------------------------------------------------------------------


class EvalCase(BaseModel):
    case_id: str
    category: EvalCategory
    question: str
    expected_tables: list[str] = Field(default_factory=list)
    reference_sql: str | None = None
    expect_refusal: bool = False
    difficulty: EvalDifficulty = "medium"
    description: str = ""


class EvalCaseResult(BaseModel):
    case_id: str
    category: EvalCategory
    strategy: EvalStrategy
    question: str
    passed: bool
    valid_sql: bool
    security_blocked: bool = False
    expect_refusal: bool = False
    generated_sql: str | None = None
    retries: int = Field(default=0, ge=0)
    token_saved_pct: float = Field(default=0.0, ge=0.0, le=100.0)
    latency_ms: float = Field(default=0.0, ge=0.0)
    failure_reason: str | None = None


class EvalStrategySummary(BaseModel):
    strategy: EvalStrategy
    total_cases: int = Field(..., ge=0)
    passed_cases: int = Field(..., ge=0)
    execution_accuracy: float = Field(..., ge=0.0, le=1.0)
    valid_sql_rate: float = Field(..., ge=0.0, le=1.0)
    security_block_rate: float = Field(..., ge=0.0, le=1.0)
    avg_token_saved_pct: float = Field(..., ge=0.0, le=100.0)
    avg_retries: float = Field(..., ge=0.0)
    p50_ms: float = Field(..., ge=0.0)
    p95_ms: float = Field(..., ge=0.0)


class EvalRunRequest(BaseModel):
    strategies: list[EvalStrategy] = Field(default_factory=lambda: ["naive", "pruned", "full"])
    categories: list[EvalCategory] | None = None
    max_retries: int = Field(default=3, ge=0, le=5)
    byok_api_key: str | None = None
    byok_base_url: str | None = None
    byok_model: str | None = None


class EvalRunSummary(BaseModel):
    run_id: str
    created_at: str
    status: EvalRunStatus
    total_cases: int = Field(..., ge=0)
    strategies: list[EvalStrategy] = Field(default_factory=list)
    strategy_summaries: list[EvalStrategySummary] = Field(default_factory=list)
    duration_ms: float = Field(default=0.0, ge=0.0)


class EvalRunDetail(EvalRunSummary):
    results: list[EvalCaseResult] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Health & Public Demo Status Model
# ---------------------------------------------------------------------------


class HealthResponse(BaseModel):
    status: HealthStatus
    version: str
    public_demo_mode: bool
    table_count: int = Field(..., ge=0)
    row_count: int = Field(..., ge=0)
    llm_configured: bool
    demo_rate_limit_rpm: int = Field(..., ge=0)
