"""FastAPI application and optional built SPA."""

import os
from collections import deque
from pathlib import Path
from time import monotonic

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse

from app.api import routes_eval, routes_health, routes_query, routes_schema
from app.api.routes_eval import EvalRunnerProtocol, create_eval_runner
from app.config import Settings
from app.db.base import DatabaseProtocol, SqlGuardProtocol
from app.engine.base import TextToSqlEngineProtocol
from app.engine.llm_client import LlmClient
from app.engine.pipeline import TextToSqlEngine
from app.schemas import EvalRunRequest, QueryRequest

ROOT = Path(__file__).resolve().parents[2]
_BYOK_PATHS = {
    "/api/query": QueryRequest,
    "/api/query/stream": QueryRequest,
    "/api/eval/runs": EvalRunRequest,
    "/api/eval/run": EvalRunRequest,
}


class RateLimiter:
    def __init__(self, rpm: int):
        self.rpm = rpm
        self._requests: deque[tuple[float, str]] = deque()
        self._counts: dict[str, int] = {}

    def allow(self, ip: str) -> bool:
        now = monotonic()
        while self._requests and self._requests[0][0] <= now - 60:
            _, expired_ip = self._requests.popleft()
            self._counts[expired_ip] -= 1
            if not self._counts[expired_ip]:
                del self._counts[expired_ip]
        count = self._counts.get(ip, 0)
        if count >= self.rpm:
            return False
        self._requests.append((now, ip))
        self._counts[ip] = count + 1
        return True


def _default_database() -> DatabaseProtocol | None:
    try:
        from app.db.database import SQLiteDatabase
    except ModuleNotFoundError as exc:
        if exc.name in {"app.db.database", "app.db.seed"}:
            return None
        raise
    path = Path(os.getenv("CHATBI_DB_PATH", ROOT / "backend" / "data" / "chatbi.db"))
    return SQLiteDatabase(path)


def _default_guard() -> SqlGuardProtocol | None:
    try:
        from app.db.sql_guard import SqlGuard
    except ModuleNotFoundError as exc:
        if exc.name == "app.db.sql_guard":
            return None
        raise
    return SqlGuard()


def create_app(
    *,
    database: DatabaseProtocol | None = None,
    guard: SqlGuardProtocol | None = None,
    engine: TextToSqlEngineProtocol | None = None,
    eval_runner: EvalRunnerProtocol | None = None,
    settings: Settings | None = None,
    llm: LlmClient | None = None,
    web_dist: Path | None = None,
) -> FastAPI:
    settings = settings or Settings.from_env()
    database = database if database is not None else _default_database()
    guard = guard if guard is not None else _default_guard()
    llm = llm if llm is not None else LlmClient(settings)
    if engine is None and database is not None and guard is not None:
        engine = TextToSqlEngine(database, guard, llm)

    if eval_runner is None and engine is not None and database is not None:
        eval_runner = create_eval_runner(engine, database)

    api = FastAPI(title="ChatBI SQL Workbench", version="0.1.0")
    api.state.settings = settings
    api.state.database = database
    api.state.guard = guard
    api.state.engine = engine
    api.state.eval_runner = eval_runner
    for router in (
        routes_health.router,
        routes_schema.router,
        routes_query.router,
        routes_eval.router,
    ):
        api.include_router(router, prefix="/api")

    @api.exception_handler(RequestValidationError)
    async def validation_error(_: Request, exc: RequestValidationError) -> JSONResponse:
        # Validation error inputs can contain the original request body or credential.
        return JSONResponse(
            {
                "detail": [
                    {"loc": error["loc"], "msg": error["msg"], "type": error["type"]}
                    for error in exc.errors()
                ]
            },
            status_code=422,
        )

    if settings.public_demo_mode:
        limiter = RateLimiter(settings.demo_rate_limit_rpm)

        @api.middleware("http")
        async def rate_limit(request: Request, call_next):
            path = request.url.path.rstrip("/")
            if not path.startswith("/api/"):
                return await call_next(request)
            ip = request.client.host if request.client else "unknown"
            if limiter.allow(ip):
                return await call_next(request)
            model = _BYOK_PATHS.get(path) if request.method == "POST" else None
            if model:
                try:
                    body = model.model_validate(await request.json())
                except ValueError:
                    pass
                else:
                    if body.byok_api_key and await llm.verify_byok(
                        body.byok_api_key,
                        body.byok_base_url,
                    ):
                        return await call_next(request)
            return JSONResponse(
                {"detail": "Demo rate limit exceeded"},
                status_code=429,
                headers={"Retry-After": "60"},
            )

    dist = (web_dist if web_dist is not None else ROOT / "web" / "dist").resolve()
    index = dist / "index.html"
    if index.is_file():

        @api.get("/{path:path}", include_in_schema=False)
        def spa(path: str) -> FileResponse:
            if path == "api" or path.startswith("api/"):
                raise HTTPException(404)
            asset = (dist / path).resolve()
            if asset.is_relative_to(dist) and asset.is_file():
                return FileResponse(asset)
            if not asset.is_relative_to(dist) or path.startswith("assets/"):
                raise HTTPException(404)
            return FileResponse(index)

    return api


app = create_app()


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=int(os.getenv("PORT", "7860")))
