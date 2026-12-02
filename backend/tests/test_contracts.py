"""Contract tests verifying all frozen Phase 0 schemas, SSE events, constants, and protocols."""

from __future__ import annotations

import asyncio
import inspect
import json
from collections.abc import AsyncIterator
from typing import get_args

import pytest
from pydantic import ValidationError

from app.db.base import PRESET_TABLES, DatabaseProtocol, SqlGuardProtocol
from app.engine.base import TextToSqlEngineProtocol
from app.schemas import (
    EVAL_CATEGORIES,
    EVAL_STRATEGIES,
    SSE_EVENT_TYPES,
    ChartSpec,
    ChartType,
    ColumnInfo,
    CorrectionAttempt,
    DatabaseSchemaResponse,
    EvalCase,
    EvalCaseResult,
    EvalCategory,
    EvalRunDetail,
    EvalRunRequest,
    EvalRunSummary,
    EvalStrategy,
    EvalStrategySummary,
    ForeignKeyInfo,
    GuardVerdict,
    HealthResponse,
    QueryRequest,
    QueryResponse,
    QueryResultData,
    SandboxExecuteRequest,
    SandboxExecuteResponse,
    SchemaPruningTrace,
    SseEvent,
    SseEventType,
    TableSchema,
)


def test_preset_tables_constant() -> None:
    expected = (
        "users",
        "categories",
        "products",
        "orders",
        "order_items",
        "subscriptions",
        "support_tickets",
        "marketing_campaigns",
    )
    assert PRESET_TABLES == expected
    assert len(PRESET_TABLES) == 8
    assert len(set(PRESET_TABLES)) == 8


def test_literal_enums_and_constants_match() -> None:
    assert get_args(SseEventType) == SSE_EVENT_TYPES
    assert get_args(EvalCategory) == EVAL_CATEGORIES
    assert get_args(EvalStrategy) == EVAL_STRATEGIES
    assert get_args(ChartType) == ("kpi", "bar", "line", "pie", "table")


def test_schema_metadata_models_roundtrip() -> None:
    col = ColumnInfo(
        name="user_id",
        data_type="INTEGER",
        nullable=False,
        primary_key=True,
        description="Primary key",
        sample_values=["1", "2", "3"],
    )
    fk = ForeignKeyInfo(column="user_id", ref_table="users", ref_column="user_id")
    table = TableSchema(
        name="orders",
        description="Order headers",
        row_count=2500,
        columns=[col],
        foreign_keys=[fk],
        ddl="CREATE TABLE orders (order_id INTEGER PRIMARY KEY, user_id INTEGER);",
    )
    db_schema = DatabaseSchemaResponse(
        database_name="chatbi_demo",
        dialect="sqlite",
        table_count=8,
        total_rows=10000,
        tables=[table],
    )
    restored = DatabaseSchemaResponse.model_validate_json(db_schema.model_dump_json())
    assert restored == db_schema

    trace = SchemaPruningTrace(
        total_tables=8,
        selected_tables=["orders", "users"],
        table_scores={"orders": 0.95, "users": 0.82, "products": 0.12},
        tokens_full=1200,
        tokens_pruned=360,
        token_saved_pct=70.0,
    )
    assert SchemaPruningTrace.model_validate_json(trace.model_dump_json()) == trace


def test_guard_verdict_and_sandbox_models_roundtrip() -> None:
    blocked = GuardVerdict(
        allowed=False,
        risk_level="blocked",
        blocked_reason="DDL statement DROP is prohibited",
        detected_statements=["Drop"],
        rewritten_sql=None,
        limit_applied=False,
    )
    assert GuardVerdict.model_validate_json(blocked.model_dump_json()) == blocked

    req = SandboxExecuteRequest(sql="SELECT * FROM users", max_rows=50)
    assert req.max_rows == 50

    allowed = GuardVerdict(
        allowed=True,
        risk_level="safe",
        detected_statements=["Select"],
        rewritten_sql="SELECT * FROM users LIMIT 50",
        limit_applied=True,
    )
    result = QueryResultData(
        columns=["user_id", "name"],
        rows=[{"user_id": 1, "name": "Alice"}],
        row_count=1,
        truncated=False,
        execution_ms=1.4,
    )
    resp = SandboxExecuteResponse(sql=req.sql, guard_verdict=allowed, result=result)
    assert SandboxExecuteResponse.model_validate_json(resp.model_dump_json()) == resp


def test_query_request_and_response_roundtrip() -> None:
    req = QueryRequest(
        question="Top 5 products by revenue in 2025",
        strategy="full",
        max_retries=3,
        byok_api_key="sk-test",
        byok_base_url="https://api.example.com/v1",
        byok_model="gpt-4o-mini",
    )
    assert QueryRequest.model_validate_json(req.model_dump_json()) == req

    verdict = GuardVerdict(
        allowed=True,
        risk_level="safe",
        detected_statements=["Select"],
        rewritten_sql="SELECT p.name, SUM(oi.line_total) AS revenue FROM products p LIMIT 5",
        limit_applied=False,
    )
    attempt = CorrectionAttempt(
        attempt=1,
        sql="SELECT p.name, SUM(oi.line_total) AS revenue FROM products p LIMIT 5",
        guard_verdict=verdict,
        status="success",
        latency_ms=42.5,
    )
    chart = ChartSpec(
        chart_type="bar",
        title="Top 5 Products by Revenue",
        x_key="name",
        y_keys=["revenue"],
        series_label="Revenue",
        reason="Categorical ranking with single numeric measure",
    )
    result = QueryResultData(
        columns=["name", "revenue"],
        rows=[{"name": "Pro Widget", "revenue": 12500.5}],
        row_count=1,
        truncated=False,
        execution_ms=3.2,
    )
    trace = SchemaPruningTrace(
        total_tables=8,
        selected_tables=["products", "order_items", "orders"],
        table_scores={"products": 0.91, "order_items": 0.88, "orders": 0.77},
        tokens_full=1100,
        tokens_pruned=440,
        token_saved_pct=60.0,
    )
    resp = QueryResponse(
        query_id="q-001",
        question=req.question,
        strategy=req.strategy,
        status="success",
        sql=verdict.rewritten_sql,
        guard_verdict=verdict,
        pruning_trace=trace,
        attempts=[attempt],
        result=result,
        chart=chart,
        answer="Pro Widget led revenue with $12,500.50.",
        total_latency_ms=128.4,
        used_mock_llm=False,
    )
    assert QueryResponse.model_validate_json(resp.model_dump_json()) == resp


def test_query_request_validation_constraints() -> None:
    with pytest.raises(ValidationError):
        QueryRequest(question="")

    with pytest.raises(ValidationError):
        QueryRequest(question="Valid", max_retries=6)

    with pytest.raises(ValidationError):
        QueryRequest(question="Valid", strategy="invalid")  # type: ignore[arg-type]


@pytest.mark.parametrize("event_name", SSE_EVENT_TYPES)
def test_sse_event_all_types_and_wire_format(event_name: str) -> None:
    ev = SseEvent(event=event_name, data={"ok": True}, timestamp_ms=1700000000000)  # type: ignore[arg-type]
    restored = SseEvent.model_validate_json(ev.model_dump_json())
    assert restored == ev

    wire = ev.format_sse()
    assert wire.startswith(f"event: {event_name}\ndata: ")
    assert wire.endswith("\n\n")
    data_line = wire.splitlines()[1].removeprefix("data: ")
    assert json.loads(data_line) == {"ok": True}


def test_eval_models_roundtrip() -> None:
    case = EvalCase(
        case_id="agg-01",
        category="aggregation",
        question="Total completed revenue by region",
        expected_tables=["users", "orders"],
        reference_sql=(
            "SELECT u.region, SUM(o.total_amount) "
            "FROM users u JOIN orders o ON u.user_id = o.user_id "
            "GROUP BY u.region"
        ),
        expect_refusal=False,
        difficulty="easy",
    )
    assert EvalCase.model_validate_json(case.model_dump_json()) == case

    req = EvalRunRequest()
    assert req.strategies == ["naive", "pruned", "full"]
    assert req.categories is None

    case_result = EvalCaseResult(
        case_id="agg-01",
        category="aggregation",
        strategy="full",
        question=case.question,
        passed=True,
        valid_sql=True,
        security_blocked=False,
        expect_refusal=False,
        generated_sql=case.reference_sql,
        retries=0,
        token_saved_pct=62.5,
        latency_ms=85.0,
    )
    summary = EvalStrategySummary(
        strategy="full",
        total_cases=25,
        passed_cases=23,
        execution_accuracy=0.92,
        valid_sql_rate=0.96,
        security_block_rate=1.0,
        avg_token_saved_pct=58.4,
        avg_retries=0.24,
        p50_ms=72.0,
        p95_ms=210.5,
    )
    run_summary = EvalRunSummary(
        run_id="run-001",
        created_at="2025-12-01T00:00:00Z",
        status="completed",
        total_cases=25,
        strategies=["full"],
        strategy_summaries=[summary],
        duration_ms=2450.0,
    )
    assert EvalRunSummary.model_validate_json(run_summary.model_dump_json()) == run_summary

    run_detail = EvalRunDetail(**run_summary.model_dump(), results=[case_result])
    assert EvalRunDetail.model_validate_json(run_detail.model_dump_json()) == run_detail


def test_health_response_roundtrip() -> None:
    health = HealthResponse(
        status="ok",
        version="0.1.0",
        public_demo_mode=True,
        table_count=8,
        row_count=10250,
        llm_configured=False,
        demo_rate_limit_rpm=20,
    )
    assert HealthResponse.model_validate_json(health.model_dump_json()) == health


def test_protocols_runtime_conformance_and_signatures() -> None:
    class StubGuard:
        def inspect_and_rewrite(self, sql: str, *, default_limit: int = 200) -> GuardVerdict:
            return GuardVerdict(
                allowed=True,
                risk_level="safe",
                detected_statements=["Select"],
                rewritten_sql=f"{sql} LIMIT {default_limit}",
                limit_applied=True,
            )

    class StubDatabase:
        def get_schema(self) -> DatabaseSchemaResponse:
            return DatabaseSchemaResponse(
                database_name="stub",
                table_count=0,
                total_rows=0,
                tables=[],
            )

        def get_table_schema(self, table_name: str) -> TableSchema | None:
            return None

        def execute_readonly(
            self,
            sql: str,
            *,
            max_rows: int = 200,
            timeout_ms: int = 5000,
        ) -> QueryResultData:
            return QueryResultData(columns=[], rows=[], row_count=0)

        def get_total_row_count(self) -> int:
            return 0

    class StubEngine:
        async def run_query(self, request: QueryRequest) -> QueryResponse:
            return QueryResponse(
                query_id="stub",
                question=request.question,
                strategy=request.strategy,
                status="success",
            )

        async def stream_query(self, request: QueryRequest) -> AsyncIterator[SseEvent]:
            yield SseEvent(event="done", data={"query_id": "stub"})

    guard = StubGuard()
    db = StubDatabase()
    engine = StubEngine()

    assert isinstance(guard, SqlGuardProtocol)
    assert isinstance(db, DatabaseProtocol)
    assert isinstance(engine, TextToSqlEngineProtocol)

    assert "default_limit" in inspect.signature(SqlGuardProtocol.inspect_and_rewrite).parameters
    assert "max_rows" in inspect.signature(DatabaseProtocol.execute_readonly).parameters
    assert "timeout_ms" in inspect.signature(DatabaseProtocol.execute_readonly).parameters

    async def _exercise_engine() -> list[SseEvent]:
        req = QueryRequest(question="Count users")
        resp = await engine.run_query(req)
        assert resp.status == "success"
        events = [ev async for ev in engine.stream_query(req)]
        return events

    streamed = asyncio.run(_exercise_engine())
    assert len(streamed) == 1
    assert streamed[0].event == "done"
