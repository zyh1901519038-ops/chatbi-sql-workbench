import json
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.engine.llm_client import LlmClient
from app.main import create_app
from app.schemas import EvalRunDetail, QueryResponse


@pytest.fixture
def database_path(tmp_path, monkeypatch):
    path = tmp_path / "data" / "chatbi.db"
    monkeypatch.setenv("DATABASE_PATH", str(path))
    return path


def test_seed_and_static_workbench(database_path, tmp_path):
    dist = tmp_path / "dist"
    dist.mkdir()
    (dist / "index.html").write_text("<title>ChatBI</title>", encoding="utf-8")
    assert database_path.is_file() is False
    for _ in range(2):
        with TestClient(create_app(settings=Settings(), web_dist=dist)) as client:
            schema = client.get("/api/schema").json()
            assert schema["table_count"] == len(schema["tables"]) == 8
            assert schema["total_rows"] == sum(t["row_count"] for t in schema["tables"]) == 10496
            assert client.get("/").status_code == 200
            assert client.get("/workbench").text == "<title>ChatBI</title>"
            assert client.get("/api/missing").status_code == 404
    assert database_path.is_file()


def test_sse_pruning_correction_and_sandbox(database_path):
    with TestClient(create_app(settings=Settings())) as client:
        response = client.post(
            "/api/query/stream",
            json={"question": "Show the top 1 customer by region", "strategy": "full"},
        )
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/event-stream")
        frames = [
            (event.removeprefix("event: "), json.loads(data.removeprefix("data: ")))
            for event, data in (frame.splitlines() for frame in response.text.strip().split("\n\n"))
        ]
        assert [event for event, _ in frames] == [
            "schema_pruned", "sql_generated", "guard_checked", "correction_retry",
            "sql_generated", "guard_checked", "query_executed", "chart_ready",
            "answer_delta", "done",
        ]
        assert frames[3][1]["status"] == "execution_error"
        done = QueryResponse.model_validate(frames[-1][1])
        assert done.status == "success"
        assert done.result and done.result.row_count > 0
        assert done.pruning_trace and done.pruning_trace.token_saved_pct > 0
        assert [attempt.status for attempt in done.attempts] == ["execution_error", "success"]

        blocked = client.post("/api/sandbox/execute", json={"sql": "DROP TABLE orders"})
        assert blocked.status_code == 200
        assert blocked.json()["guard_verdict"]["allowed"] is False
        assert blocked.json()["result"] is None
        allowed = client.post("/api/sandbox/execute", json={"sql": "SELECT COUNT(*) FROM orders"})
        assert allowed.status_code == 200
        assert allowed.json()["guard_verdict"]["allowed"] is True
        assert allowed.json()["result"]["row_count"] == 1


def test_eval_full_matrix_and_reports(database_path):
    with TestClient(create_app(settings=Settings())) as client:
        cases = client.get("/api/eval/cases").json()
        repeat_customers = next(case for case in cases if case["case_id"] == "wf-03")
        query = client.post("/api/query", json={"question": repeat_customers["question"]})
        assert query.status_code == 200
        result = QueryResponse.model_validate(query.json()).result
        assert result and result.row_count == 50 and not result.truncated

        response = client.post("/api/eval/run", json={})
        assert response.status_code == 200
        detail = EvalRunDetail.model_validate(response.json())
        assert detail.status == "completed"
        assert len({result.case_id for result in detail.results}) == 25
        assert len(detail.results) == 75
        passed = {summary.strategy: summary.passed_cases for summary in detail.strategy_summaries}
        assert passed == {"naive": 21, "pruned": 23, "full": 25}
        assert all(result.passed for result in detail.results if result.case_id == "wf-03")
        report = f"/api/eval/runs/{detail.run_id}/report"
        markdown = client.get(report, params={"format": "markdown"})
        assert markdown.status_code == 200
        assert markdown.headers["content-type"].startswith("text/markdown")
        assert detail.run_id in markdown.text
        html = client.get(report, params={"format": "html"})
        assert html.status_code == 200
        assert html.headers["content-type"].startswith("text/html")
        assert detail.run_id in html.text
        assert "<script src=" not in html.text


def test_public_demo_byok_is_request_scoped(database_path, tmp_path):
    credential = uuid4().hex
    methods = []

    def provider(request: httpx.Request) -> httpx.Response:
        assert request.headers["Authorization"] == f"Bearer {credential}"
        methods.append(request.method)
        if request.method == "GET":
            return httpx.Response(200, json={"data": []})
        return httpx.Response(
            200, json={"choices": [{"message": {"content": "SELECT COUNT(*) FROM orders"}}]}
        )

    settings = Settings(public_demo_mode=True, demo_rate_limit_rpm=1)
    llm = LlmClient(settings, httpx.MockTransport(provider))
    with TestClient(create_app(settings=settings, llm=llm)) as client:
        assert database_path.is_file()
        original = database_path.read_bytes()
        assert client.get("/api/health").status_code == 200
        body = {"question": "Count orders"}
        limited = client.post("/api/query", json=body)
        assert limited.status_code == 429
        assert limited.headers["retry-after"] == "60"
        response = client.post("/api/query", json={**body, "byok_api_key": credential})
        assert response.status_code == 200
        assert response.json()["status"] == "success"
        assert response.json()["used_mock_llm"] is False
        assert credential not in response.text
        assert client.post("/api/query", json=body).status_code == 429
    assert methods == ["GET", "POST"]
    assert set(tmp_path.rglob("*")) == {database_path.parent, database_path}
    assert database_path.read_bytes() == original
