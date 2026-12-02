"""Execute one shared pipeline for JSON and staged SSE responses."""

import sqlite3
from collections.abc import AsyncIterator
from time import perf_counter
from uuid import uuid4

from starlette.concurrency import run_in_threadpool

from app.db.base import DatabaseProtocol, SqlGuardProtocol
from app.engine.chart import recommend_chart
from app.engine.llm_client import GenerationError, LlmClient, QueryRefused
from app.engine.pruner import prune_schema
from app.schemas import (
    CorrectionAttempt,
    GuardVerdict,
    QueryRequest,
    QueryResponse,
    SseEvent,
)


class TextToSqlEngine:
    def __init__(self, database: DatabaseProtocol, guard: SqlGuardProtocol, llm: LlmClient):
        self.database = database
        self.guard = guard
        self.llm = llm

    async def run_query(self, request: QueryRequest) -> QueryResponse:
        async for event in self._events(request):
            if event.event == "done":
                return QueryResponse.model_validate(event.data)
        raise RuntimeError("Query pipeline ended without a result")

    async def stream_query(self, request: QueryRequest) -> AsyncIterator[SseEvent]:
        try:
            async for event in self._events(request):
                yield event
        except Exception:
            yield SseEvent(
                event="error",
                data={
                    "message": "查询服务暂时无法完成请求。",
                    "code": "QUERY_FAILED",
                },
            )

    async def _events(self, request: QueryRequest) -> AsyncIterator[SseEvent]:
        started = perf_counter()
        response = QueryResponse(
            query_id=uuid4().hex,
            question=request.question,
            strategy=request.strategy,
            status="error",
            used_mock_llm=self.llm.uses_mock(request),
        )
        schema = await run_in_threadpool(self.database.get_schema)
        tables, trace = prune_schema(request.question, schema, full=request.strategy == "naive")
        response.pruning_trace = trace
        yield SseEvent(event="schema_pruned", data=trace.model_dump(mode="json"))

        previous = None
        retries = request.max_retries if request.strategy == "full" else 0
        for number in range(1, retries + 2):
            attempt_started = perf_counter()
            try:
                candidate = await self.llm.generate(request, tables, previous)
            except QueryRefused as exc:
                response.status = "refused"
                response.error_message = str(exc)
                verdict = GuardVerdict(
                    allowed=False,
                    risk_level="blocked",
                    blocked_reason=str(exc),
                )
                response.guard_verdict = verdict
                response.attempts.append(
                    CorrectionAttempt(
                        attempt=number,
                        sql="",
                        guard_verdict=verdict,
                        status="guard_blocked",
                        error_message=str(exc),
                        latency_ms=(perf_counter() - attempt_started) * 1000,
                    )
                )
                yield SseEvent(
                    event="guard_checked",
                    data={
                        "attempt": number,
                        "verdict": verdict.model_dump(mode="json"),
                    },
                )
                break
            except GenerationError as exc:
                response.status = "error"
                response.error_message = str(exc)
                response.attempts.append(
                    CorrectionAttempt(
                        attempt=number,
                        sql="",
                        guard_verdict=GuardVerdict(allowed=False, risk_level="blocked"),
                        status="llm_error",
                        error_message=str(exc),
                        latency_ms=(perf_counter() - attempt_started) * 1000,
                    )
                )
                break

            response.sql = candidate.sql
            yield SseEvent(event="sql_generated", data={"attempt": number, "sql": candidate.sql})
            verdict = await run_in_threadpool(self.guard.inspect_and_rewrite, candidate.sql)
            response.guard_verdict = verdict
            yield SseEvent(
                event="guard_checked",
                data={
                    "attempt": number,
                    "verdict": verdict.model_dump(mode="json"),
                },
            )
            attempt = CorrectionAttempt(
                attempt=number,
                sql=candidate.sql,
                guard_verdict=verdict,
                status="success",
                reflection=candidate.reflection,
            )
            if verdict.allowed:
                response.sql = verdict.rewritten_sql or candidate.sql
                try:
                    response.result = await run_in_threadpool(
                        self.database.execute_readonly,
                        response.sql,
                    )
                except (sqlite3.Error, TimeoutError, ValueError, RuntimeError) as exc:
                    attempt.status = "execution_error"
                    attempt.error_message = execution_error(exc)
            else:
                attempt.status = "guard_blocked"
                attempt.error_message = verdict.blocked_reason or "SQL 未通过只读检查。"

            attempt.latency_ms = (perf_counter() - attempt_started) * 1000
            response.attempts.append(attempt)
            response.error_message = attempt.error_message
            if response.result is not None:
                response.status = "success"
                yield SseEvent(
                    event="query_executed",
                    data={
                        "attempt": number,
                        "result": response.result.model_dump(mode="json"),
                    },
                )
                response.chart = recommend_chart(response.result)
                yield SseEvent(event="chart_ready", data=response.chart.model_dump(mode="json"))
                response.answer = _summarize(response)
                yield SseEvent(event="answer_delta", data={"delta": response.answer})
                break

            response.status = "error" if verdict.allowed else "refused"
            if number <= retries:
                attempt.reflection = f"根据本轮反馈修正 SQL：{attempt.error_message}"
                previous = attempt
                yield SseEvent(event="correction_retry", data=attempt.model_dump(mode="json"))

        response.total_latency_ms = (perf_counter() - started) * 1000
        yield SseEvent(event="done", data=response.model_dump(mode="json"))


def execution_error(exc: Exception) -> str:
    if isinstance(exc, (sqlite3.Error, TimeoutError)):
        return str(exc)[:500] or "SQL 执行失败。"
    return "SQL 执行失败。"


def _summarize(response: QueryResponse) -> str:
    result = response.result
    if not result or not result.rows:
        return "查询完成，没有符合条件的数据。"
    if result.row_count == 1:
        return (
            "查询结果："
            + "，".join(
                f"{column} 为 {result.rows[0].get(column, '—')}" for column in result.columns
            )
            + "。"
        )
    suffix = "，已达到展示上限" if result.truncated else ""
    return f"查询返回 {result.row_count} 行数据{suffix}。"
