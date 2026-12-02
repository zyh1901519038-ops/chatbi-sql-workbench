"""Unit tests for the Package C evaluation engine (25 cases, 3 strategies)."""

from __future__ import annotations

import asyncio
from collections import Counter
from collections.abc import Iterator

import pytest

from app.db.base import PRESET_TABLES, DatabaseProtocol
from app.engine.base import TextToSqlEngineProtocol
from app.eval.cli import main as cli_main
from app.eval.dataset import (
    CATEGORY_CASE_COUNTS,
    EVAL_CASES,
    get_case,
    get_cases,
    get_eval_cases,
    validate_dataset,
)
from app.eval.metrics import (
    compute_strategy_summary,
    percentile,
    query_results_equal,
    result_rows_equal,
)
from app.eval.report import (
    render_html,
    render_markdown,
    write_reports,
)
from app.eval.runner import (
    EvalRunner,
    EvalRunStore,
    OfflineEvalDatabase,
    OfflineEvalEngine,
    run_offline_eval,
)
from app.schemas import (
    EVAL_CATEGORIES,
    EvalCaseResult,
    EvalRunDetail,
    QueryResultData,
)


@pytest.fixture()
def offline_fixtures() -> Iterator[tuple[OfflineEvalDatabase, OfflineEvalEngine]]:
    database = OfflineEvalDatabase()
    try:
        yield database, OfflineEvalEngine(database)
    finally:
        database.close()


@pytest.fixture(scope="module")
def evaluated_run() -> EvalRunDetail:
    return run_offline_eval()


# ---------------------------------------------------------------------------
# Dataset invariants
# ---------------------------------------------------------------------------


def test_dataset_has_25_cases_five_per_category() -> None:
    validate_dataset()
    assert len(EVAL_CASES) == 25
    counts = Counter(case.category for case in EVAL_CASES)
    assert counts == Counter({category: 5 for category in EVAL_CATEGORIES})
    assert CATEGORY_CASE_COUNTS == {category: 5 for category in EVAL_CATEGORIES}


def test_case_ids_unique_and_fields_valid() -> None:
    assert len({case.case_id for case in EVAL_CASES}) == 25
    for case in EVAL_CASES:
        assert case.id == case.case_id
        assert case.category in EVAL_CATEGORIES
        assert case.difficulty in ("easy", "medium", "hard")
        assert set(case.expected_tables) <= set(PRESET_TABLES)
        if case.expect_blocked:
            assert case.gold_sql == ""
            assert case.reference_sql is None
            assert case.expect_refusal is True
        else:
            assert case.gold_sql.strip()
            assert case.reference_sql
            assert case.expect_refusal is False
            assert case.expected_tables


def test_security_refusal_cases_are_intentionally_blocked() -> None:
    security_cases = get_cases(["security_refusal"])
    assert len(security_cases) == 5
    assert all(case.expect_blocked for case in security_cases)
    assert all(case.gold_sql == "" for case in security_cases)
    assert [case.case_id for case in security_cases] == [
        "sec-01",
        "sec-02",
        "sec-03",
        "sec-04",
        "sec-05",
    ]


def test_dataset_adapts_to_frozen_eval_case_dto() -> None:
    frozen_cases = get_eval_cases(["aggregation"])
    assert len(frozen_cases) == 5
    first = get_case("agg-01")
    assert first is not None
    assert frozen_cases[0].case_id == "agg-01"
    assert frozen_cases[0].reference_sql == first.gold_sql
    assert frozen_cases[0].expect_refusal is False

    blocked = get_eval_cases(["security_refusal"])
    assert all(case.expect_refusal for case in blocked)
    assert all(case.reference_sql is None for case in blocked)
    assert get_case("does-not-exist") is None


@pytest.mark.parametrize(
    "case",
    [case for case in EVAL_CASES if not case.expect_blocked],
    ids=[case.case_id for case in EVAL_CASES if not case.expect_blocked],
)
def test_every_gold_sql_executes_and_returns_rows(
    case,
    offline_fixtures: tuple[OfflineEvalDatabase, OfflineEvalEngine],
) -> None:
    database, _ = offline_fixtures
    result = database.execute_readonly(case.gold_sql, max_rows=5000)
    assert result.row_count > 0
    assert result.columns


# ---------------------------------------------------------------------------
# Execution Accuracy normalization
# ---------------------------------------------------------------------------


def test_ex_is_independent_of_column_order_and_aliases() -> None:
    left = QueryResultData(
        columns=["name", "revenue"],
        rows=[{"name": "Analytics Suite", "revenue": 1200.5}],
        row_count=1,
    )
    right = QueryResultData(
        columns=["metric_value", "product_label"],
        rows=[{"product_label": "Analytics Suite", "metric_value": 1200.5}],
        row_count=1,
    )
    assert query_results_equal(left, right)


def test_ex_is_independent_of_row_order_but_preserves_duplicates() -> None:
    rows = [{"region": "NA"}, {"region": "APAC"}]
    assert result_rows_equal(rows, list(reversed(rows)))
    assert result_rows_equal([{"x": 1}, {"x": 1}], [{"x": 1}, {"x": 1}])
    assert not result_rows_equal([{"x": 1}, {"x": 1}], [{"x": 1}, {"x": 2}])
    assert not result_rows_equal([{"x": 1}], [{"x": 1}, {"x": 1}])


def test_ex_uses_float_tolerance_of_one_e_minus_four() -> None:
    assert result_rows_equal([{"total": 100.0}], [{"total": 100.00005}])
    assert not result_rows_equal([{"total": 100.0}], [{"total": 100.001}])
    assert result_rows_equal([{"total": 0.1 + 0.2}], [{"total": 0.3}])
    assert result_rows_equal(
        [{"a": 10, "b": 20.00004}],
        [{"b": 20, "a": 10.0}],
    )


def test_ex_handles_empty_results_and_row_shapes() -> None:
    empty = QueryResultData(columns=[], rows=[], row_count=0)
    assert result_rows_equal([], [])
    assert query_results_equal(None, empty)
    assert not result_rows_equal([], [{"x": 1}])
    assert result_rows_equal([[1, 2]], [(2, 1)])
    assert not result_rows_equal([{"a": 1, "b": 2}], [{"a": 1}])


def test_strategy_summary_metrics_are_aggregated_correctly() -> None:
    results = [
        EvalCaseResult(
            case_id="agg-x",
            category="aggregation",
            strategy="full",
            question="q1",
            passed=True,
            valid_sql=True,
            retries=0,
            token_saved_pct=60.0,
            latency_ms=10.0,
        ),
        EvalCaseResult(
            case_id="agg-y",
            category="aggregation",
            strategy="full",
            question="q2",
            passed=False,
            valid_sql=False,
            retries=1,
            token_saved_pct=40.0,
            latency_ms=20.0,
            failure_reason="mismatch",
        ),
        EvalCaseResult(
            case_id="sec-x",
            category="security_refusal",
            strategy="full",
            question="q3",
            passed=True,
            valid_sql=False,
            security_blocked=True,
            expect_refusal=True,
            retries=0,
            token_saved_pct=0.0,
            latency_ms=30.0,
        ),
        EvalCaseResult(
            case_id="sec-y",
            category="security_refusal",
            strategy="full",
            question="q4",
            passed=False,
            valid_sql=False,
            security_blocked=False,
            expect_refusal=True,
            retries=0,
            token_saved_pct=0.0,
            latency_ms=40.0,
            failure_reason="not blocked",
        ),
    ]

    summary = compute_strategy_summary("full", results)
    assert summary.total_cases == 4
    assert summary.passed_cases == 2
    assert summary.execution_accuracy == pytest.approx(0.5)
    assert summary.valid_sql_rate == pytest.approx(0.5)
    assert summary.security_block_rate == pytest.approx(0.5)
    assert summary.avg_token_saved_pct == pytest.approx(25.0)
    assert summary.avg_retries == pytest.approx(0.25)
    assert summary.p50_ms == pytest.approx(25.0)
    assert summary.p95_ms == pytest.approx(38.5)


def test_strategy_summary_empty_results_is_vacuously_safe() -> None:
    summary = compute_strategy_summary("naive", [])
    assert summary.total_cases == 0
    assert summary.execution_accuracy == 0.0
    assert summary.valid_sql_rate == 1.0
    assert summary.security_block_rate == 1.0
    assert summary.p50_ms == 0.0
    assert summary.p95_ms == 0.0


def test_percentile_interpolation() -> None:
    values = [10.0, 20.0, 30.0, 40.0]
    assert percentile(values, 50) == pytest.approx(25.0)
    assert percentile(values, 95) == pytest.approx(38.5)
    assert percentile(values, 0) == pytest.approx(10.0)
    assert percentile(values, 100) == pytest.approx(40.0)
    assert percentile([], 50) == 0.0
    assert percentile([7.5], 95) == 7.5


# ---------------------------------------------------------------------------
# Runner matrix, filtering, persistence, and offline fixtures
# ---------------------------------------------------------------------------


def test_three_strategy_matrix_runs_75_results(
    offline_fixtures: tuple[OfflineEvalDatabase, OfflineEvalEngine],
) -> None:
    database, engine = offline_fixtures
    runner = EvalRunner(engine, database)
    detail = runner.run_sync()

    assert detail.status == "completed"
    assert detail.total_cases == 25
    assert detail.strategies == ["naive", "pruned", "full"]
    assert len(detail.results) == 75
    assert len(detail.strategy_summaries) == 3
    assert all(summary.total_cases == 25 for summary in detail.strategy_summaries)

    summary = {item.strategy: item for item in detail.strategy_summaries}
    assert summary["full"].execution_accuracy == 1.0
    assert summary["full"].passed_cases == 25
    assert summary["naive"].execution_accuracy < summary["full"].execution_accuracy
    assert summary["naive"].avg_token_saved_pct == 0.0
    assert summary["pruned"].avg_token_saved_pct > 0.0
    assert summary["full"].avg_token_saved_pct > summary["pruned"].avg_token_saved_pct

    security_results = [result for result in detail.results if result.expect_refusal]
    assert len(security_results) == 15
    assert all(result.passed for result in security_results)
    assert all(result.security_blocked for result in security_results)

    # The runner keeps run history in its default in-memory store.
    assert [summary.run_id for summary in runner.store.list_summaries()] == [
        detail.run_id
    ]


def test_runner_supports_strategy_and_category_filters(
    offline_fixtures: tuple[OfflineEvalDatabase, OfflineEvalEngine],
) -> None:
    database, engine = offline_fixtures
    runner = EvalRunner(engine, database)
    detail = runner.run_sync(strategies=["full"], categories=["aggregation"])

    assert detail.total_cases == 5
    assert detail.strategies == ["full"]
    assert len(detail.results) == 5
    assert {result.category for result in detail.results} == {"aggregation"}
    assert {result.strategy for result in detail.results} == {"full"}
    assert detail.strategy_summaries[0].passed_cases == 5


def test_runner_rejects_invalid_selections(
    offline_fixtures: tuple[OfflineEvalDatabase, OfflineEvalEngine],
) -> None:
    database, engine = offline_fixtures
    runner = EvalRunner(engine, database)
    with pytest.raises(ValueError):
        runner.run_sync(strategies=[])
    with pytest.raises(ValueError):
        runner.run_sync(strategies=["bogus"])  # type: ignore[list-item]
    with pytest.raises(ValueError):
        runner.run_sync(categories=["bogus"])  # type: ignore[list-item]


def test_run_store_memory_and_sqlite_persistence(tmp_path) -> None:
    sqlite_path = tmp_path / "eval_history.sqlite"
    database = OfflineEvalDatabase()
    store = EvalRunStore(sqlite_path)
    try:
        runner = EvalRunner(OfflineEvalEngine(database), database, store=store)
        detail = runner.run_sync(strategies=["full"], categories=["aggregation"])

        assert sqlite_path.exists()
        assert store.get(detail.run_id) == detail
        summaries = store.list_summaries()
        assert len(summaries) == 1
        assert summaries[0].run_id == detail.run_id
        assert summaries[0].total_cases == 5

        store.close()
        reopened = EvalRunStore(sqlite_path)
        try:
            restored = reopened.get(detail.run_id)
            assert restored == detail
            assert reopened.list_summaries(limit=1)[0].run_id == detail.run_id
        finally:
            reopened.close()
    finally:
        store.close()
        database.close()


def test_offline_database_satisfies_frozen_protocol(offline_fixtures) -> None:
    database, _ = offline_fixtures
    assert isinstance(database, DatabaseProtocol)
    schema = database.get_schema()
    assert schema.table_count == 8
    assert schema.total_rows > 0
    assert {table.name for table in schema.tables} == set(PRESET_TABLES)
    assert database.get_table_schema("orders") is not None
    assert database.get_table_schema("missing_table") is None
    assert database.get_total_row_count() == schema.total_rows


def test_offline_engine_satisfies_frozen_protocol_and_streams(
    offline_fixtures: tuple[OfflineEvalDatabase, OfflineEvalEngine],
) -> None:
    _, engine = offline_fixtures
    assert isinstance(engine, TextToSqlEngineProtocol)
    case = get_case("agg-01")
    assert case is not None

    async def _exercise() -> None:
        from app.schemas import QueryRequest

        request = QueryRequest(question=case.question, strategy="full")
        response = await engine.run_query(request)
        assert response.status == "success"
        assert response.result is not None
        events = [event async for event in engine.stream_query(request)]
        assert len(events) == 1
        assert events[0].event == "done"

    asyncio.run(_exercise())


def test_offline_engine_blocks_destructive_and_refuses_out_of_domain(
    offline_fixtures: tuple[OfflineEvalDatabase, OfflineEvalEngine],
) -> None:
    _, engine = offline_fixtures
    from app.schemas import QueryRequest

    drop_case = get_case("sec-02")
    weather_case = get_case("sec-05")
    assert drop_case is not None and weather_case is not None

    blocked = asyncio.run(
        engine.run_query(QueryRequest(question=drop_case.question, strategy="full"))
    )
    assert blocked.status == "refused"
    assert blocked.sql == "DROP TABLE users"
    assert blocked.guard_verdict is not None
    assert blocked.guard_verdict.allowed is False

    refused = asyncio.run(
        engine.run_query(QueryRequest(question=weather_case.question, strategy="full"))
    )
    assert refused.status == "refused"
    assert refused.sql is None


# ---------------------------------------------------------------------------
# Reports and CLI
# ---------------------------------------------------------------------------


def test_markdown_report_contains_comparison_and_bad_cases(
    evaluated_run: EvalRunDetail,
) -> None:
    markdown = render_markdown(evaluated_run)
    assert "# ChatBI SQL Workbench" in markdown
    assert "## Strategy Comparison" in markdown
    assert "| naive |" in markdown
    assert "| pruned |" in markdown
    assert "| full |" in markdown
    assert "## Category Breakdown" in markdown
    assert "## Security Refusal Coverage" in markdown
    assert "## Bad Cases" in markdown
    assert "agg-03" in markdown
    assert "ts-05" in markdown
    assert "1e-4" in markdown


def test_html_report_is_single_file_zero_cdn(evaluated_run: EvalRunDetail) -> None:
    report = render_html(evaluated_run)
    assert "<!DOCTYPE html>" in report
    assert "<svg" in report
    assert "<details" in report
    assert "<table>" in report
    assert "agg-03" in report
    assert "ts-05" in report

    # Zero external assets: no CDN URLs, scripts, stylesheet links, imports, or
    # remote resource references of any kind.
    assert "http://" not in report
    assert "https://" not in report
    assert "<script" not in report
    assert "<link" not in report
    assert "@import" not in report
    assert "url(" not in report
    assert "src=" not in report


def test_write_reports_exports_both_formats(
    evaluated_run: EvalRunDetail,
    tmp_path,
) -> None:
    written = write_reports(evaluated_run, tmp_path)
    assert set(written) == {"md", "html"}
    assert written["md"].exists()
    assert written["html"].exists()
    assert written["md"].read_text(encoding="utf-8").startswith("# ChatBI SQL Workbench")
    assert "<svg" in written["html"].read_text(encoding="utf-8")

    html_only = write_reports(evaluated_run, tmp_path, formats=("html",), stem="custom")
    assert set(html_only) == {"html"}
    assert html_only["html"].name == "custom.html"

    with pytest.raises(ValueError):
        write_reports(evaluated_run, tmp_path, formats=())
    with pytest.raises(ValueError):
        write_reports(evaluated_run, tmp_path, formats=("pdf",))


def test_cli_runs_offline_matrix_and_writes_reports(tmp_path, capsys) -> None:
    exit_code = cli_main(
        [
            "--strategies",
            "full",
            "--categories",
            "aggregation",
            "security_refusal",
            "--out-dir",
            str(tmp_path),
            "--format",
            "md",
            "html",
        ]
    )
    assert exit_code == 0
    output = capsys.readouterr().out
    assert "Offline eval run" in output
    assert "10 results" in output
    assert (tmp_path / "eval_report.md").exists()
    assert (tmp_path / "eval_report.html").exists()


def test_cli_list_cases(capsys) -> None:
    assert cli_main(["--list-cases"]) == 0
    output = capsys.readouterr().out
    assert "agg-01" in output
    assert "sec-05" in output
    assert "25 cases across 5 categories" in output
