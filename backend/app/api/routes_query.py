import sqlite3
from collections.abc import AsyncIterator

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse

from app.api.routes_schema import get_database
from app.engine.base import TextToSqlEngineProtocol
from app.engine.pipeline import execution_error
from app.schemas import (
    QueryRequest,
    QueryResponse,
    SandboxExecuteRequest,
    SandboxExecuteResponse,
)

router = APIRouter()


def get_engine(request: Request) -> TextToSqlEngineProtocol:
    engine = request.app.state.engine
    if engine is None:
        raise HTTPException(503, "Query engine unavailable")
    return engine


@router.post("/query", response_model=QueryResponse)
async def query(body: QueryRequest, request: Request) -> QueryResponse:
    return await get_engine(request).run_query(body)


@router.post("/query/stream")
async def query_stream(body: QueryRequest, request: Request) -> StreamingResponse:
    engine = get_engine(request)

    async def frames() -> AsyncIterator[str]:
        async for event in engine.stream_query(body):
            yield event.format_sse()

    return StreamingResponse(
        frames(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.post("/sandbox/execute", response_model=SandboxExecuteResponse)
def sandbox(body: SandboxExecuteRequest, request: Request) -> SandboxExecuteResponse:
    database = get_database(request)
    guard = request.app.state.guard
    if guard is None:
        raise HTTPException(503, "SQL guard unavailable")

    verdict = guard.inspect_and_rewrite(body.sql, default_limit=body.max_rows)
    output = SandboxExecuteResponse(sql=body.sql, guard_verdict=verdict)
    if not verdict.allowed:
        output.error_message = verdict.blocked_reason or "SQL 未通过只读检查。"
        return output

    try:
        output.result = database.execute_readonly(
            verdict.rewritten_sql or body.sql,
            max_rows=body.max_rows,
        )
    except (sqlite3.Error, TimeoutError, ValueError, RuntimeError) as exc:
        output.error_message = execution_error(exc)
    return output
