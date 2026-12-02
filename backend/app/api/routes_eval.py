"""Evaluation endpoints with a clean unavailable state before runner integration."""

from collections.abc import AsyncIterator
from typing import Literal, Protocol

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import PlainTextResponse

from app.db.base import DatabaseProtocol
from app.engine.base import TextToSqlEngineProtocol
from app.schemas import (
    EvalCase,
    EvalRunDetail,
    EvalRunRequest,
    EvalRunSummary,
    QueryRequest,
    QueryResponse,
    SseEvent,
)

router = APIRouter(prefix="/eval")


class EvalRunnerProtocol(Protocol):
    def list_cases(self) -> list[EvalCase]: ...
    def list_runs(self) -> list[EvalRunSummary]: ...
    def get_run(self, run_id: str) -> EvalRunDetail | None: ...
    async def run(self, request: EvalRunRequest) -> EvalRunDetail | EvalRunSummary: ...


@router.get("/cases", response_model=list[EvalCase])
def list_cases(request: Request) -> list[EvalCase]:
    runner = request.app.state.eval_runner
    return runner.list_cases() if runner else []


@router.get("/runs", response_model=list[EvalRunSummary])
def list_runs(request: Request) -> list[EvalRunSummary]:
    runner = request.app.state.eval_runner
    return runner.list_runs() if runner else []


@router.post("/run", response_model=EvalRunDetail | EvalRunSummary)
@router.post("/runs", response_model=EvalRunDetail | EvalRunSummary)
async def create_run(
    body: EvalRunRequest,
    request: Request,
) -> EvalRunDetail | EvalRunSummary:
    runner = request.app.state.eval_runner
    if runner is None:
        raise HTTPException(503, "Evaluation runner unavailable")
    return await runner.run(body)


@router.get("/runs/{run_id}", response_model=EvalRunDetail)
def get_run(run_id: str, request: Request) -> EvalRunDetail:
    runner = request.app.state.eval_runner
    run = runner.get_run(run_id) if runner else None
    if run is None:
        raise HTTPException(404, f"Eval run '{run_id}' not found")
    return run


@router.get("/runs/{run_id}/report", response_model=EvalRunDetail)
def get_report(
    run_id: str,
    request: Request,
    format: Literal["json", "markdown"] = "json",
) -> EvalRunDetail | PlainTextResponse:
    detail = get_run(run_id, request)
    if format == "json":
        return detail
    try:
        from app.eval.report import render_markdown
    except ModuleNotFoundError as exc:
        if exc.name in {"app.eval", "app.eval.report"}:
            raise HTTPException(503, "Evaluation report renderer unavailable") from None
        raise
    return PlainTextResponse(render_markdown(detail), media_type="text/markdown")


class _RequestEngine:
    """Bind caller credentials to a single evaluation invocation."""

    def __init__(self, engine: TextToSqlEngineProtocol, request: EvalRunRequest):
        self.engine = engine
        self.byok = (
            request.byok_api_key,
            request.byok_base_url,
            request.byok_model,
        )

    def _bind(self, request: QueryRequest) -> QueryRequest:
        api_key, base_url, model = self.byok
        return request.model_copy(
            update={
                "byok_api_key": api_key,
                "byok_base_url": base_url,
                "byok_model": model,
            }
        )

    async def run_query(self, request: QueryRequest) -> QueryResponse:
        return await self.engine.run_query(self._bind(request))

    def stream_query(self, request: QueryRequest) -> AsyncIterator[SseEvent]:
        return self.engine.stream_query(self._bind(request))


def create_eval_runner(
    engine: TextToSqlEngineProtocol,
    database: DatabaseProtocol,
) -> EvalRunnerProtocol | None:
    try:
        from app.eval.dataset import get_eval_cases
        from app.eval.runner import EvalRunner, EvalRunStore
    except ModuleNotFoundError as exc:
        if exc.name in {"app.eval", "app.eval.dataset", "app.eval.runner"}:
            return None
        raise

    store = EvalRunStore()

    class IntegratedEvalRunner:
        def list_cases(self) -> list[EvalCase]:
            return list(get_eval_cases())

        def list_runs(self) -> list[EvalRunSummary]:
            return store.list_summaries()

        def get_run(self, run_id: str) -> EvalRunDetail | None:
            return store.get(run_id)

        async def run(self, request: EvalRunRequest) -> EvalRunDetail:
            runner = EvalRunner(_RequestEngine(engine, request), database, store=store)
            try:
                return await runner.run(
                    strategies=request.strategies,
                    categories=request.categories,
                    max_retries=request.max_retries,
                )
            except ValueError as exc:
                raise HTTPException(422, str(exc)) from None

    return IntegratedEvalRunner()
