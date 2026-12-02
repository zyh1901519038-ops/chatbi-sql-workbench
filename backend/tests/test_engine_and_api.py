import asyncio
import json
import sqlite3
from contextlib import closing

import httpx
import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.db.base import PRESET_TABLES
from app.engine.chart import recommend_chart
from app.engine.llm_client import LlmClient
from app.engine.pipeline import TextToSqlEngine
from app.engine.pruner import prune_schema
from app.main import RateLimiter, create_app
from app.schemas import (
    ColumnInfo,
    DatabaseSchemaResponse,
    EvalCase,
    EvalRunDetail,
    EvalRunRequest,
    ForeignKeyInfo,
    GuardVerdict,
    QueryRequest,
    QueryResultData,
    TableSchema,
)

DDL = """
CREATE TABLE users (user_id INTEGER PRIMARY KEY, name TEXT, region TEXT);
CREATE TABLE categories (category_id INTEGER PRIMARY KEY, name TEXT);
CREATE TABLE products (product_id INTEGER PRIMARY KEY, name TEXT,
    category_id INTEGER REFERENCES categories);
CREATE TABLE orders (order_id INTEGER PRIMARY KEY, user_id INTEGER REFERENCES users,
    campaign_id INTEGER REFERENCES marketing_campaigns, order_date TEXT, status TEXT,
    total_amount REAL);
CREATE TABLE order_items (item_id INTEGER PRIMARY KEY, order_id INTEGER REFERENCES orders,
    product_id INTEGER REFERENCES products, quantity INTEGER, line_total REAL);
CREATE TABLE subscriptions (user_id INTEGER REFERENCES users, status TEXT, mrr_amount REAL);
CREATE TABLE support_tickets (user_id INTEGER REFERENCES users, order_id INTEGER REFERENCES orders,
    csat_score INTEGER);
CREATE TABLE marketing_campaigns (campaign_id INTEGER PRIMARY KEY, channel TEXT, spend REAL);

INSERT INTO users VALUES (1, 'Ada', 'APAC'), (2, 'Lin', 'EMEA');
INSERT INTO categories VALUES (1, 'Computing'), (2, 'Music');
INSERT INTO products VALUES (1, 'Monitor', 1), (2, 'Headphones', 2);
INSERT INTO orders VALUES
    (1, 1, NULL, '2025-01-12', 'completed', 100),
    (2, 2, NULL, '2025-02-13', 'completed', 60);
INSERT INTO order_items VALUES (1, 1, 1, 1, 100), (2, 2, 2, 1, 60);
"""


def _memory_db() -> sqlite3.Connection:
    connection = sqlite3.connect(":memory:")
    connection.row_factory = sqlite3.Row
    connection.executescript(DDL)
    connection.execute("PRAGMA query_only = ON")
    return connection


class DB:
    def get_schema(self):
        with closing(_memory_db()) as connection:
            tables = []
            for name in PRESET_TABLES:
                schema = connection.execute(
                    "SELECT sql FROM sqlite_schema WHERE name = ?",
                    (name,),
                ).fetchone()
                columns = connection.execute("SELECT * FROM pragma_table_info(?)", (name,))
                keys = connection.execute("SELECT * FROM pragma_foreign_key_list(?)", (name,))
                tables.append(
                    TableSchema(
                        name=name,
                        ddl=schema["sql"],
                        columns=[
                            ColumnInfo(name=row["name"], data_type=row["type"]) for row in columns
                        ],
                        foreign_keys=[
                            ForeignKeyInfo(
                                column=row["from"], ref_table=row["table"], ref_column=""
                            )
                            for row in keys
                        ],
                        row_count=connection.execute(f"SELECT COUNT(*) FROM {name}").fetchone()[0],
                    )
                )
        return DatabaseSchemaResponse(
            database_name="test",
            tables=tables,
            table_count=len(tables),
            total_rows=sum(table.row_count for table in tables),
        )

    def get_table_schema(self, table_name):
        return next((table for table in self.get_schema().tables if table.name == table_name), None)

    def get_total_row_count(self):
        return self.get_schema().total_rows

    def execute_readonly(self, sql, *, max_rows=200, timeout_ms=5000):
        with closing(_memory_db()) as connection:
            cursor = connection.execute(sql)
            columns = [column[0] for column in cursor.description]
            rows = [dict(row) for row in cursor.fetchmany(max_rows + 1)]
        return QueryResultData(
            columns=columns,
            rows=rows[:max_rows],
            row_count=min(len(rows), max_rows),
            truncated=len(rows) > max_rows,
        )


class Guard:
    def inspect_and_rewrite(self, sql, *, default_limit=200):
        if not sql.lstrip().upper().startswith(("SELECT ", "WITH ")):
            return GuardVerdict(allowed=False, risk_level="blocked", blocked_reason="Read only")
        return GuardVerdict(allowed=True, risk_level="safe", rewritten_sql=sql)


class EvalStub:
    def __init__(self):
        self.runs = {}

    def list_cases(self):
        return [EvalCase(case_id="sample", question="GMV", category="aggregation")]

    def list_runs(self):
        return list(reversed(self.runs.values()))

    def get_run(self, run_id):
        return self.runs.get(run_id)

    async def run(self, request: EvalRunRequest):
        run_id = f"run-{len(self.runs) + 1}"
        detail = EvalRunDetail(
            run_id=run_id,
            created_at="2025-01-01",
            status="completed",
            total_cases=1,
            strategies=request.strategies,
        )
        self.runs[run_id] = detail
        return detail


@pytest.fixture
def client():
    return TestClient(
        create_app(
            database=DB(),
            guard=Guard(),
            eval_runner=EvalStub(),
            settings=Settings(),
        )
    )


def test_schema_bm25_foreign_keys_and_token_savings():
    schema = DB().get_schema()
    _, trace = prune_schema("订单明细 order_items quantity", schema)
    assert {"order_items", "orders", "products"} <= set(trace.selected_tables)
    assert 2 <= len(trace.selected_tables) <= 4
    assert trace.tokens_full > trace.tokens_pruned > 0
    assert trace.token_saved_pct == pytest.approx(
        (1 - trace.tokens_pruned / trace.tokens_full) * 100,
    )
    assert trace.table_scores["order_items"] > trace.table_scores["support_tickets"]
    assert set(trace.table_scores) == set(PRESET_TABLES)

    _, naive = prune_schema("订单明细", schema, full=True)
    assert set(naive.selected_tables) == set(PRESET_TABLES)
    assert naive.tokens_full == naive.tokens_pruned
    assert naive.token_saved_pct == 0
    assert trace == prune_schema("订单明细 order_items quantity", schema)[1]


@pytest.mark.parametrize(
    ("rows", "kind", "x_key"),
    [
        ([{"total": 100}], "kpi", None),
        ([{"month": "2025-01", "total": 100}, {"month": "2025-02", "total": 50}], "line", "month"),
        ([{"region": "A", "total": 5}, {"region": "B", "total": 3}], "pie", "region"),
        ([{"region": "A", "total": -5}, {"region": "B", "total": 3}], "bar", "region"),
        ([{"region": "A"}, {"region": "B"}], "table", None),
    ],
)
def test_chart_recommendations(rows, kind, x_key):
    chart = recommend_chart(QueryResultData(columns=list(rows[0]), rows=rows, row_count=len(rows)))
    assert chart.chart_type == kind
    assert chart.x_key == x_key
    assert chart.reason


@pytest.mark.parametrize(
    ("question", "expected"),
    [
        ("品类营收排行", {"naive": "error", "pruned": "success", "full": "success"}),
        ("按区域取 Top 1 客户排名", {"naive": "error", "pruned": "error", "full": "success"}),
    ],
)
def test_strategy_comparison_and_self_correction(question, expected):
    engine = TextToSqlEngine(DB(), Guard(), LlmClient(Settings()))
    for strategy, status in expected.items():
        output = asyncio.run(engine.run_query(QueryRequest(question=question, strategy=strategy)))
        assert output.status == status, output
        assert output.used_mock_llm
        if strategy != "full":
            assert len(output.attempts) == 1
        elif "Top" in question:
            failed, corrected = output.attempts
            assert failed.status == "execution_error"
            assert failed.error_message and failed.reflection
            assert corrected.status == "success" and corrected.reflection
            assert output.result.row_count == 2


def test_sse_order_and_payloads(client):
    with client.stream(
        "POST",
        "/api/query/stream",
        json={
            "question": "按区域取 Top 1 客户排名",
            "max_retries": 1,
        },
    ) as response:
        assert response.status_code == 200
        assert response.headers["content-type"] == "text/event-stream; charset=utf-8"
        assert response.headers["x-accel-buffering"] == "no"
        assert response.headers["cache-control"] == "no-cache"
        lines = [line for line in response.iter_lines() if line]
    events = [line.removeprefix("event: ") for line in lines[::2]]
    payloads = [json.loads(line.removeprefix("data: ")) for line in lines[1::2]]
    assert events == [
        "schema_pruned",
        "sql_generated",
        "guard_checked",
        "correction_retry",
        "sql_generated",
        "guard_checked",
        "query_executed",
        "chart_ready",
        "answer_delta",
        "done",
    ]
    assert payloads[3]["status"] == "execution_error"
    assert payloads[4]["attempt"] == 2
    assert payloads[-1]["status"] == "success"
    assert payloads[-1]["answer"] == payloads[-2]["delta"]


def test_query_retry_budget_and_refusal(client):
    body = {"question": "按区域取 Top 1 客户排名", "max_retries": 0}
    exhausted = client.post("/api/query", json=body).json()
    assert exhausted["status"] == "error" and len(exhausted["attempts"]) == 1
    denied = client.post("/api/query", json={"question": "删除所有用户"}).json()
    assert denied["status"] == "refused"
    assert denied["guard_verdict"]["allowed"] is False
    assert denied["result"] is None


def test_rest_routes(client):
    health = client.get("/api/health")
    assert health.status_code == 200 and health.json()["table_count"] == 8
    assert client.get("/api/schema").status_code == 200
    assert client.get("/api/schema/orders").status_code == 200
    assert client.get("/api/schema/missing").status_code == 404
    result = client.post("/api/sandbox/execute", json={"sql": "SELECT 1 AS num"})
    assert result.status_code == 200 and result.json()["result"]["rows"] == [{"num": 1}]
    blocked = client.post("/api/sandbox/execute", json={"sql": "not-a-query"})
    assert blocked.status_code == 200
    assert not blocked.json()["guard_verdict"]["allowed"]
    assert blocked.json()["result"] is None
    assert client.post("/api/query", json={"question": "GMV"}).status_code == 200
    assert client.post("/api/query", json={"question": ""}).status_code == 422
    assert client.get("/api/eval/cases").status_code == 200
    for route in ("/api/eval/run", "/api/eval/runs"):
        created = client.post(route, json={})
        assert created.status_code == 200
        path = f"/api/eval/runs/{created.json()['run_id']}"
        assert client.get(path).status_code == 200
        assert client.get(f"{path}/report").json() == created.json()
    assert len(client.get("/api/eval/runs").json()) == 2
    assert client.get("/api/eval/runs/missing").status_code == 404
    assert client.get("/api/eval/runs/missing/report").status_code == 404


def test_spa_fallback(tmp_path):
    (tmp_path / "index.html").write_text("<main>Workbench</main>", encoding="utf-8")
    assets = tmp_path / "assets"
    assets.mkdir()
    (assets / "app.js").write_text("export {}", encoding="utf-8")
    client = TestClient(create_app(database=DB(), guard=Guard(), web_dist=tmp_path))
    assert client.get("/workbench/query").text == "<main>Workbench</main>"
    assert client.get("/assets/app.js").text == "export {}"
    assert client.get("/assets/missing.js").status_code == 404
    assert client.get("/api/missing").status_code == 404


def test_demo_rate_limit_byok_scope_and_redaction(tmp_path, monkeypatch, caplog):
    monkeypatch.chdir(tmp_path)
    key = "test-key-never-persisted"
    calls = []

    def provider(request):
        calls.append(request.url.path)
        if request.headers["Authorization"] != f"Bearer {key}":
            return httpx.Response(401)
        if request.method == "GET":
            return httpx.Response(200, json={"data": []})
        payload = json.loads(request.content)
        assert key not in request.content.decode()
        assert payload["model"] == "deepseek-chat"
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": "SELECT 1 AS answer"}}],
            },
        )

    settings = Settings(public_demo_mode=True, demo_rate_limit_rpm=1)
    llm = LlmClient(settings, httpx.MockTransport(provider))
    client = TestClient(create_app(database=DB(), guard=Guard(), llm=llm, settings=settings))
    body = {"question": "GMV"}
    assert client.post("/api/query", json=body).json()["used_mock_llm"]
    invalid = client.post("/api/query", json={**body, "byok_api_key": "invalid"})
    assert invalid.status_code == 429
    denied = client.post("/api/query/stream", json=body)
    assert denied.status_code == 429 and denied.headers["retry-after"] == "60"
    invalid_destination = client.post(
        "/api/query",
        json={
            **body,
            "byok_api_key": key,
            "byok_base_url": "https://example.test/v1",
        },
    )
    assert invalid_destination.status_code == 429

    live = client.post(
        "/api/query",
        json={
            **body,
            "byok_api_key": key,
            "byok_base_url": "https://api.deepseek.com",
        },
    )
    assert live.status_code == 200 and not live.json()["used_mock_llm"]
    assert calls == ["/v1/models", "/models", "/chat/completions"]
    assert client.post("/api/query", json=body).status_code == 429
    assert key not in live.text + caplog.text and not list(tmp_path.iterdir())


def test_validation_error_omits_inputs(client):
    key = "secret-in-invalid-payload"
    response = client.post("/api/query", json={"question": "", "byok_api_key": {"key": key}})
    assert response.status_code == 422
    assert key not in response.text


def test_live_guard_rejection_is_reflected_and_retried():
    calls = []

    def provider(request):
        assert request.url.host == "api.openai.com"
        assert request.headers["Authorization"] == "Bearer service-key"
        messages = json.loads(request.content)["messages"]
        calls.append(messages)
        content = "draft" if len(calls) == 1 else "SELECT 42 AS answer"
        return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})

    llm = LlmClient(Settings(llm_api_key="service-key"), httpx.MockTransport(provider))
    engine = TextToSqlEngine(DB(), Guard(), llm)
    result = asyncio.run(
        engine.run_query(
            QueryRequest(
                question="GMV",
                max_retries=1,
                byok_base_url="https://api.deepseek.com",
            )
        )
    )

    assert result.status == "success" and not result.used_mock_llm
    assert [attempt.status for attempt in result.attempts] == ["guard_blocked", "success"]
    assert calls[1][-2:] == [
        {"role": "assistant", "content": "draft"},
        {"role": "user", "content": "Read only"},
    ]
    assert result.result.rows == [{"answer": 42}]


def test_stream_terminates_with_safe_error_on_dependency_failure():
    class UnavailableDatabase(DB):
        def get_schema(self):
            raise RuntimeError("internal database detail")

    client = TestClient(create_app(database=UnavailableDatabase(), guard=Guard()))
    response = client.post("/api/query/stream", json={"question": "GMV"})
    assert response.status_code == 200
    assert response.text.startswith("event: error\n")
    assert response.text.endswith("\n\n")
    assert "internal database detail" not in response.text


def test_sliding_window_expires_and_is_per_ip(monkeypatch):
    now = 100.0
    monkeypatch.setattr("app.main.monotonic", lambda: now)
    limiter = RateLimiter(2)
    assert limiter.allow("first")
    now += 15
    assert limiter.allow("first")
    assert not limiter.allow("first")
    assert limiter.allow("second")
    now += 45
    assert limiter.allow("first")
    assert not limiter.allow("first")
