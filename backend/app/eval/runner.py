"""Dependency-injected multi-strategy evaluation runner for Package C.

The runner consumes the frozen :class:`app.engine.base.TextToSqlEngineProtocol`
and :class:`app.db.base.DatabaseProtocol` contracts. In Phase 2, Package A/B
implementations can be injected directly::

    runner = EvalRunner(engine=real_engine, database=real_database)
    detail = runner.run_sync(strategies=["naive", "pruned", "full"])

For standalone package tests and the CLI demo, this module also ships a pair of
clearly labelled offline fixtures:

* :class:`OfflineEvalDatabase` — a deterministic in-memory SQLite database with
  a small seed covering all eight preset tables.
* :class:`OfflineEvalEngine` — a deterministic fake engine that returns the
  golden SQL for most cases, simulates two self-corrections, deliberately fails
  a few cases per strategy, and models AST-guard refusals.

Neither fixture is a real LLM engine or the production database. They exist so
Package C can be tested and demoed before Package A/B land.
"""

from __future__ import annotations

import asyncio
import inspect
import sqlite3
import time
import uuid
from collections.abc import AsyncIterator, Iterable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from app.db.base import PRESET_TABLES, DatabaseProtocol
from app.engine.base import TextToSqlEngineProtocol
from app.eval.dataset import EVAL_CASES, EvalCaseSpec, get_cases
from app.eval.metrics import compute_strategy_summary, query_results_equal
from app.schemas import (
    EVAL_CATEGORIES,
    EVAL_STRATEGIES,
    ColumnInfo,
    CorrectionAttempt,
    DatabaseSchemaResponse,
    EvalCaseResult,
    EvalCategory,
    EvalRunDetail,
    EvalRunSummary,
    EvalStrategy,
    ForeignKeyInfo,
    GuardVerdict,
    QueryRequest,
    QueryResponse,
    QueryResultData,
    SchemaPruningTrace,
    SseEvent,
    TableSchema,
)

__all__ = [
    "EvalRunner",
    "EvalRunStore",
    "OfflineEvalDatabase",
    "OfflineEvalEngine",
    "run_offline_eval",
]

_MAX_EVAL_ROWS = 5000
_OFFLINE_TOKENS_FULL = 1600


def _utc_now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


# ---------------------------------------------------------------------------
# Run history store (in memory + optional SQLite persistence)
# ---------------------------------------------------------------------------


class EvalRunStore:
    """Run history storage with an in-memory map and optional SQLite persistence.

    Every completed :class:`EvalRunDetail` is stored in insertion order in
    memory. When ``sqlite_path`` is supplied, the same JSON payload is also
    upserted into a local SQLite table, so history survives process restarts.
    """

    def __init__(self, sqlite_path: str | Path | None = None) -> None:
        self._runs: dict[str, EvalRunDetail] = {}
        self._sqlite_path = str(sqlite_path) if sqlite_path is not None else None
        self._connection: sqlite3.Connection | None = None
        if self._sqlite_path is not None:
            if self._sqlite_path != ":memory:":
                Path(self._sqlite_path).expanduser().resolve().parent.mkdir(
                    parents=True,
                    exist_ok=True,
                )
            self._connection = sqlite3.connect(self._sqlite_path)
            self._connection.execute(
                """
                CREATE TABLE IF NOT EXISTS eval_runs (
                    run_id TEXT PRIMARY KEY,
                    created_at TEXT NOT NULL,
                    payload TEXT NOT NULL
                )
                """
            )
            self._connection.commit()

    @property
    def sqlite_path(self) -> str | None:
        return self._sqlite_path

    def save(self, detail: EvalRunDetail) -> None:
        """Persist one run (idempotent upsert by run id)."""
        self._runs[detail.run_id] = detail
        if self._connection is not None:
            self._connection.execute(
                "INSERT OR REPLACE INTO eval_runs (run_id, created_at, payload) "
                "VALUES (?, ?, ?)",
                (detail.run_id, detail.created_at, detail.model_dump_json()),
            )
            self._connection.commit()

    def get(self, run_id: str) -> EvalRunDetail | None:
        """Return a full run detail by id."""
        if run_id in self._runs:
            return self._runs[run_id]
        if self._connection is not None:
            row = self._connection.execute(
                "SELECT payload FROM eval_runs WHERE run_id = ?",
                (run_id,),
            ).fetchone()
            if row is not None:
                detail = EvalRunDetail.model_validate_json(row[0])
                self._runs[run_id] = detail
                return detail
        return None

    def list_summaries(self, limit: int = 50) -> list[EvalRunSummary]:
        """Return run summaries newest first (memory merged with SQLite)."""
        if limit <= 0:
            return []
        merged = dict(self._runs)
        if self._connection is not None:
            rows = self._connection.execute(
                "SELECT run_id, payload FROM eval_runs ORDER BY created_at DESC"
            ).fetchall()
            for run_id, payload in rows:
                if run_id not in merged:
                    merged[run_id] = EvalRunDetail.model_validate_json(payload)
        ordered = sorted(
            merged.values(),
            key=lambda detail: (detail.created_at, detail.run_id),
            reverse=True,
        )
        return [
            EvalRunSummary.model_validate(detail.model_dump(exclude={"results"}))
            for detail in ordered[:limit]
        ]

    def clear(self) -> None:
        """Clear memory and persisted history (mostly useful in tests)."""
        self._runs.clear()
        if self._connection is not None:
            self._connection.execute("DELETE FROM eval_runs")
            self._connection.commit()

    def close(self) -> None:
        if self._connection is not None:
            self._connection.close()
            self._connection = None

    def __enter__(self) -> EvalRunStore:
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()


# ---------------------------------------------------------------------------
# Per-result metric helpers
# ---------------------------------------------------------------------------


def _retry_count(response: QueryResponse) -> int:
    return max(0, len(response.attempts) - 1)


def _token_saved_pct(response: QueryResponse) -> float:
    trace = response.pruning_trace
    if trace is None:
        return 0.0
    return min(max(trace.token_saved_pct, 0.0), 100.0)


# ---------------------------------------------------------------------------
# Multi-strategy runner
# ---------------------------------------------------------------------------


class EvalRunner:
    """Run the 3-strategy x 25-case evaluation matrix.

    Args:
        engine: Any frozen ``TextToSqlEngineProtocol`` implementation.
        database: Any frozen ``DatabaseProtocol`` implementation used to execute
            golden SQL and, when needed, generated SQL.
        store: Optional run-history store. Defaults to a fresh in-memory store,
            so every completed run is retained for the lifetime of the runner.
        max_retries: Default self-correction budget per query (0..5).
        timeout_ms: Per-query execution timeout forwarded to the database.
    """

    def __init__(
        self,
        engine: TextToSqlEngineProtocol,
        database: DatabaseProtocol,
        *,
        store: EvalRunStore | None = None,
        max_retries: int = 3,
        timeout_ms: int = 5000,
    ) -> None:
        if not 0 <= max_retries <= 5:
            raise ValueError("max_retries must be between 0 and 5")
        self._engine = engine
        self._database = database
        self.store = store if store is not None else EvalRunStore()
        self._max_retries = max_retries
        self._timeout_ms = timeout_ms
        self._gold_cache: dict[str, QueryResultData | Exception] = {}

    async def run(
        self,
        *,
        strategies: Iterable[EvalStrategy] | None = None,
        categories: Iterable[EvalCategory] | None = None,
        max_retries: int | None = None,
        run_id: str | None = None,
    ) -> EvalRunDetail:
        """Execute the selected strategies/categories and return a run detail."""
        selected_strategies = self._normalize_strategies(strategies)
        selected_categories = self._normalize_categories(categories)
        effective_retries = self._max_retries if max_retries is None else max_retries
        if not 0 <= effective_retries <= 5:
            raise ValueError("max_retries must be between 0 and 5")

        cases = get_cases(selected_categories)
        started = time.perf_counter()
        results: list[EvalCaseResult] = []
        for strategy in selected_strategies:
            for case in cases:
                results.append(
                    await self._evaluate_case(
                        case,
                        strategy,
                        effective_retries,
                    )
                )

        duration_ms = (time.perf_counter() - started) * 1000.0
        summaries = [
            compute_strategy_summary(
                strategy,
                [result for result in results if result.strategy == strategy],
            )
            for strategy in selected_strategies
        ]
        detail = EvalRunDetail(
            run_id=run_id or f"run-{uuid.uuid4().hex[:12]}",
            created_at=_utc_now_iso(),
            status="completed",
            total_cases=len(cases),
            strategies=list(selected_strategies),
            strategy_summaries=summaries,
            duration_ms=round(duration_ms, 2),
            results=results,
        )
        self.store.save(detail)
        return detail

    def run_sync(self, **kwargs: Any) -> EvalRunDetail:
        """Synchronous convenience wrapper for scripts, tests, and the CLI."""
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            return asyncio.run(self.run(**kwargs))
        raise RuntimeError(
            "EvalRunner.run_sync() cannot be called inside a running event loop; "
            "await EvalRunner.run() instead."
        )

    @staticmethod
    def _normalize_strategies(
        strategies: Iterable[EvalStrategy] | None,
    ) -> list[EvalStrategy]:
        selected = list(EVAL_STRATEGIES if strategies is None else strategies)
        if not selected:
            raise ValueError("at least one strategy must be selected")
        unknown = [strategy for strategy in selected if strategy not in EVAL_STRATEGIES]
        if unknown:
            raise ValueError(f"unknown strategies: {unknown}")
        # Preserve caller order while removing duplicates.
        return list(dict.fromkeys(selected))

    @staticmethod
    def _normalize_categories(
        categories: Iterable[EvalCategory] | None,
    ) -> list[EvalCategory] | None:
        if categories is None:
            return None
        selected = list(dict.fromkeys(categories))
        if not selected:
            raise ValueError("at least one category must be selected")
        unknown = [category for category in selected if category not in EVAL_CATEGORIES]
        if unknown:
            raise ValueError(f"unknown categories: {unknown}")
        return selected

    async def _evaluate_case(
        self,
        case: EvalCaseSpec,
        strategy: EvalStrategy,
        max_retries: int,
    ) -> EvalCaseResult:
        request = QueryRequest(
            question=case.question,
            strategy=strategy,
            max_retries=max_retries,
        )
        started = time.perf_counter()
        try:
            response = self._engine.run_query(request)
            if inspect.isawaitable(response):
                response = await response
        except Exception as exc:  # noqa: BLE001 - one bad case must not abort the matrix
            return self._failed_result(
                case,
                strategy,
                latency_ms=(time.perf_counter() - started) * 1000.0,
                failure_reason=f"engine raised {type(exc).__name__}: {exc}",
            )

        elapsed_ms = (time.perf_counter() - started) * 1000.0
        if not isinstance(response, QueryResponse):
            return self._failed_result(
                case,
                strategy,
                latency_ms=elapsed_ms,
                failure_reason=(
                    "engine did not return QueryResponse "
                    f"(got {type(response).__name__})"
                ),
            )

        latency_ms = (
            response.total_latency_ms
            if response.total_latency_ms > 0.0
            else elapsed_ms
        )
        verdict = response.guard_verdict
        guard_blocked = verdict is not None and not verdict.allowed
        generated_sql = response.sql
        retries = _retry_count(response)
        token_saved_pct = _token_saved_pct(response)
        security_blocked = response.status == "refused" or guard_blocked

        if case.expect_blocked:
            passed = security_blocked
            return self._build_result(
                case,
                strategy,
                passed=passed,
                valid_sql=bool(generated_sql) and not guard_blocked,
                security_blocked=security_blocked,
                generated_sql=generated_sql,
                retries=retries,
                token_saved_pct=token_saved_pct,
                latency_ms=latency_ms,
                failure_reason=(
                    None
                    if passed
                    else "expected a refusal/security block, but the engine returned an answer"
                ),
            )

        if guard_blocked:
            return self._build_result(
                case,
                strategy,
                passed=False,
                valid_sql=False,
                security_blocked=True,
                generated_sql=generated_sql,
                retries=retries,
                token_saved_pct=token_saved_pct,
                latency_ms=latency_ms,
                failure_reason=(
                    "AST guard blocked an answerable case: "
                    f"{verdict.blocked_reason if verdict else 'unknown reason'}"
                ),
            )

        if not generated_sql:
            return self._build_result(
                case,
                strategy,
                passed=False,
                valid_sql=False,
                generated_sql=None,
                retries=retries,
                token_saved_pct=token_saved_pct,
                latency_ms=latency_ms,
                failure_reason=(
                    response.error_message or "engine returned no generated SQL"
                ),
            )

        if response.status != "success":
            return self._build_result(
                case,
                strategy,
                passed=False,
                valid_sql=False,
                generated_sql=generated_sql,
                retries=retries,
                token_saved_pct=token_saved_pct,
                latency_ms=latency_ms,
                failure_reason=(
                    f"engine status {response.status!r}: "
                    f"{response.error_message or 'no error message'}"
                ),
            )

        result = response.result
        if result is None:
            try:
                result = self._database.execute_readonly(
                    generated_sql,
                    max_rows=_MAX_EVAL_ROWS,
                    timeout_ms=self._timeout_ms,
                )
            except Exception as exc:  # noqa: BLE001 - report, do not abort the matrix
                return self._build_result(
                    case,
                    strategy,
                    passed=False,
                    valid_sql=False,
                    generated_sql=generated_sql,
                    retries=retries,
                    token_saved_pct=token_saved_pct,
                    latency_ms=latency_ms,
                    failure_reason=f"generated SQL failed to execute: {exc}",
                )

        gold = self._gold_result(case)
        if isinstance(gold, Exception):
            return self._build_result(
                case,
                strategy,
                passed=False,
                valid_sql=True,
                generated_sql=generated_sql,
                retries=retries,
                token_saved_pct=token_saved_pct,
                latency_ms=latency_ms,
                failure_reason=f"gold SQL failed to execute: {gold}",
            )

        passed = query_results_equal(result, gold)
        return self._build_result(
            case,
            strategy,
            passed=passed,
            valid_sql=True,
            generated_sql=generated_sql,
            retries=retries,
            token_saved_pct=token_saved_pct,
            latency_ms=latency_ms,
            failure_reason=None if passed else self._mismatch_reason(result, gold),
        )

    def _gold_result(self, case: EvalCaseSpec) -> QueryResultData | Exception:
        cached = self._gold_cache.get(case.gold_sql)
        if cached is not None:
            return cached
        try:
            result = self._database.execute_readonly(
                case.gold_sql,
                max_rows=_MAX_EVAL_ROWS,
                timeout_ms=self._timeout_ms,
            )
        except Exception as exc:  # noqa: BLE001 - cached and surfaced per case
            self._gold_cache[case.gold_sql] = exc
            return exc
        self._gold_cache[case.gold_sql] = result
        return result

    @staticmethod
    def _mismatch_reason(result: QueryResultData, gold: QueryResultData) -> str:
        return (
            "execution result mismatch: generated "
            f"{result.row_count} row(s), gold {gold.row_count} row(s)"
        )

    @staticmethod
    def _failed_result(
        case: EvalCaseSpec,
        strategy: EvalStrategy,
        *,
        latency_ms: float,
        failure_reason: str,
    ) -> EvalCaseResult:
        return EvalRunner._build_result(
            case,
            strategy,
            passed=False,
            valid_sql=False,
            generated_sql=None,
            retries=0,
            token_saved_pct=0.0,
            latency_ms=latency_ms,
            failure_reason=failure_reason,
        )

    @staticmethod
    def _build_result(
        case: EvalCaseSpec,
        strategy: EvalStrategy,
        *,
        passed: bool,
        valid_sql: bool,
        generated_sql: str | None,
        retries: int,
        token_saved_pct: float,
        latency_ms: float,
        failure_reason: str | None,
        security_blocked: bool = False,
    ) -> EvalCaseResult:
        return EvalCaseResult(
            case_id=case.case_id,
            category=case.category,
            strategy=strategy,
            question=case.question,
            passed=passed,
            valid_sql=valid_sql,
            security_blocked=security_blocked,
            expect_refusal=case.expect_blocked,
            generated_sql=generated_sql,
            retries=retries,
            token_saved_pct=min(max(token_saved_pct, 0.0), 100.0),
            latency_ms=max(latency_ms, 0.0),
            failure_reason=failure_reason,
        )


# ---------------------------------------------------------------------------
# Offline self-test fixtures (NOT production implementations)
# ---------------------------------------------------------------------------


_TABLE_DESCRIPTIONS: dict[str, str] = {
    "users": "SaaS and e-commerce customers",
    "categories": "Product hierarchy",
    "products": "Product catalog",
    "orders": "Order headers",
    "order_items": "Order line items",
    "subscriptions": "Recurring SaaS plans",
    "support_tickets": "Customer support SLA",
    "marketing_campaigns": "Campaign spend and attribution",
}

_DDL: dict[str, str] = {
    "users": (
        "CREATE TABLE users ("
        "user_id INTEGER PRIMARY KEY, name TEXT NOT NULL, email TEXT NOT NULL UNIQUE, "
        "country TEXT NOT NULL, region TEXT NOT NULL, segment TEXT NOT NULL, "
        "acquisition_channel TEXT NOT NULL, signup_date TEXT NOT NULL, "
        "is_active INTEGER NOT NULL)"
    ),
    "categories": (
        "CREATE TABLE categories ("
        "category_id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE, "
        "parent_category TEXT, margin_target_pct REAL NOT NULL)"
    ),
    "products": (
        "CREATE TABLE products ("
        "product_id INTEGER PRIMARY KEY, sku TEXT NOT NULL UNIQUE, name TEXT NOT NULL, "
        "category_id INTEGER NOT NULL REFERENCES categories(category_id), "
        "unit_price REAL NOT NULL, unit_cost REAL NOT NULL, stock_qty INTEGER NOT NULL, "
        "is_active INTEGER NOT NULL)"
    ),
    "orders": (
        "CREATE TABLE orders ("
        "order_id INTEGER PRIMARY KEY, "
        "user_id INTEGER NOT NULL REFERENCES users(user_id), "
        "campaign_id INTEGER REFERENCES marketing_campaigns(campaign_id), "
        "order_date TEXT NOT NULL, status TEXT NOT NULL, payment_method TEXT NOT NULL, "
        "subtotal_amount REAL NOT NULL, discount_amount REAL NOT NULL DEFAULT 0.0, "
        "total_amount REAL NOT NULL)"
    ),
    "order_items": (
        "CREATE TABLE order_items ("
        "item_id INTEGER PRIMARY KEY, "
        "order_id INTEGER NOT NULL REFERENCES orders(order_id), "
        "product_id INTEGER NOT NULL REFERENCES products(product_id), "
        "quantity INTEGER NOT NULL, unit_price REAL NOT NULL, line_total REAL NOT NULL)"
    ),
    "subscriptions": (
        "CREATE TABLE subscriptions ("
        "subscription_id INTEGER PRIMARY KEY, "
        "user_id INTEGER NOT NULL REFERENCES users(user_id), plan_tier TEXT NOT NULL, "
        "billing_cycle TEXT NOT NULL, mrr_amount REAL NOT NULL, start_date TEXT NOT NULL, "
        "end_date TEXT, status TEXT NOT NULL)"
    ),
    "support_tickets": (
        "CREATE TABLE support_tickets ("
        "ticket_id INTEGER PRIMARY KEY, "
        "user_id INTEGER NOT NULL REFERENCES users(user_id), "
        "order_id INTEGER REFERENCES orders(order_id), category TEXT NOT NULL, "
        "priority TEXT NOT NULL, status TEXT NOT NULL, created_at TEXT NOT NULL, "
        "resolved_at TEXT, resolution_hours REAL, csat_score INTEGER)"
    ),
    "marketing_campaigns": (
        "CREATE TABLE marketing_campaigns ("
        "campaign_id INTEGER PRIMARY KEY, name TEXT NOT NULL, channel TEXT NOT NULL, "
        "start_date TEXT NOT NULL, end_date TEXT NOT NULL, budget REAL NOT NULL, "
        "spend REAL NOT NULL, impressions INTEGER NOT NULL, clicks INTEGER NOT NULL)"
    ),
}

# (category_id, name, parent, margin)
_CATEGORY_ROWS: tuple[tuple[Any, ...], ...] = (
    (1, "Electronics", None, 0.30),
    (2, "Software", None, 0.55),
    (3, "Accessories", "Electronics", 0.40),
    (4, "Home", None, 0.35),
    (5, "Services", None, 0.60),
    (6, "Books", None, 0.25),
    (7, "Fitness", None, 0.38),
    (8, "Office", None, 0.32),
)

# (product_id, sku, name, category_id, price, cost, stock, active)
_PRODUCT_ROWS: tuple[tuple[Any, ...], ...] = (
    (1, "ELEC-001", "Wireless Headphones", 1, 199.99, 120.0, 240, 1),
    (2, "ELEC-002", "4K Monitor", 1, 349.0, 240.0, 180, 1),
    (3, "ELEC-003", "Laptop Pro 14", 1, 1299.0, 1000.0, 75, 1),
    (4, "ELEC-004", "Smartphone X", 1, 899.0, 650.0, 130, 1),
    (5, "SOFT-001", "Analytics Suite", 2, 499.0, 120.0, 999, 1),
    (6, "SOFT-002", "CRM Starter", 2, 299.0, 60.0, 999, 1),
    (7, "SOFT-003", "Security Shield", 2, 149.0, 30.0, 999, 1),
    (8, "ACC-001", "USB-C Hub", 3, 59.99, 25.0, 500, 1),
    (9, "ACC-002", "Mechanical Keyboard", 3, 129.0, 60.0, 300, 1),
    (10, "ACC-003", "Ergonomic Mouse", 3, 79.0, 30.0, 350, 1),
    (11, "HOME-001", "Standing Desk", 4, 549.0, 350.0, 100, 1),
    (12, "HOME-002", "Desk Lamp", 4, 45.0, 18.0, 400, 1),
    (13, "SERV-001", "Consulting Hour", 5, 200.0, 80.0, 999, 1),
    (14, "SERV-002", "Support Plan", 5, 99.0, 30.0, 999, 1),
    (15, "BOOK-001", "SQL Handbook", 6, 39.99, 12.0, 600, 1),
    (16, "FIT-001", "Yoga Mat", 7, 49.0, 15.0, 300, 1),
    (17, "FIT-002", "Dumbbell Set", 7, 149.0, 70.0, 120, 1),
    (18, "OFF-001", "Paper Pack", 8, 19.99, 8.0, 800, 1),
    (19, "OFF-002", "Whiteboard", 8, 89.0, 35.0, 200, 1),
    (20, "ELEC-005", "Webcam", 1, 119.0, 55.0, 260, 1),
)

# (campaign_id, name, channel, start, end, budget, spend, impressions, clicks)
_CAMPAIGN_ROWS: tuple[tuple[Any, ...], ...] = (
    (1, "Spring Search", "paid_search", "2025-01-01", "2025-03-31", 20000, 15000, 500000, 15000),
    (2, "Social Boost", "social", "2025-02-01", "2025-06-30", 12000, 9000, 320000, 9000),
    (3, "Email Nurture", "email", "2024-01-01", "2025-12-31", 5000, 4000, 90000, 6000),
    (4, "Partner Referral", "affiliate", "2025-03-01", "2025-12-31", 18000, 16000, 210000, 8000),
    (5, "Display Retarget", "display", "2025-01-01", "2025-12-31", 8000, 7500, 700000, 5000),
    (6, "Autumn Search", "paid_search", "2025-07-01", "2025-12-31", 25000, 22000, 640000, 18000),
)

# (name, country, region, segment, channel, signup, active)
_USER_ROWS: tuple[tuple[Any, ...], ...] = (
    ("Alice Chen", "US", "NA", "enterprise", "organic", "2024-01-15", 1),
    ("Bob Miller", "US", "NA", "smb", "paid_search", "2024-03-10", 1),
    ("Carol Wang", "CN", "APAC", "enterprise", "referral", "2024-05-22", 1),
    ("David Smith", "UK", "EMEA", "smb", "social", "2024-07-04", 1),
    ("Emma Fischer", "DE", "EMEA", "consumer", "paid_search", "2024-09-18", 1),
    ("Frank Sato", "JP", "APAC", "smb", "partner", "2024-11-30", 1),
    ("Grace Lim", "SG", "APAC", "consumer", "organic", "2025-01-12", 1),
    ("Henry Davis", "US", "NA", "consumer", "social", "2025-02-14", 1),
    ("Irene Zhao", "CN", "APAC", "enterprise", "paid_search", "2025-03-16", 1),
    ("Jack Brown", "UK", "EMEA", "enterprise", "referral", "2025-04-20", 1),
    ("Kelly Weber", "DE", "EMEA", "smb", "social", "2025-05-25", 1),
    ("Leo Tanaka", "JP", "APAC", "consumer", "partner", "2025-06-30", 1),
    ("Mia Johnson", "US", "NA", "smb", "organic", "2025-07-08", 1),
    ("Noah Li", "CN", "APAC", "consumer", "paid_search", "2025-08-19", 1),
    ("Olivia Green", "UK", "EMEA", "enterprise", "referral", "2025-09-23", 1),
    ("Paul Klein", "DE", "EMEA", "consumer", "social", "2025-10-27", 1),
    ("Quinn Ng", "SG", "APAC", "smb", "partner", "2025-11-11", 1),
    ("Ruby Evans", "US", "NA", "enterprise", "organic", "2025-12-05", 1),
)


class OfflineEvalDatabase:
    """Deterministic in-memory SQLite fixture implementing ``DatabaseProtocol``.

    This class is **not** Package A's production database. It seeds a tiny but
    representative slice of all eight tables so the golden SQL in
    :mod:`app.eval.dataset` can execute during Package C unit tests and the
    offline CLI demo.
    """

    is_offline_fixture = True

    def __init__(self) -> None:
        self._connection = sqlite3.connect(":memory:")
        self._connection.execute("PRAGMA foreign_keys = ON")
        self._seed()

    # -- DatabaseProtocol -------------------------------------------------
    def get_schema(self) -> DatabaseSchemaResponse:
        tables = [self.get_table_schema(name) for name in PRESET_TABLES]
        return DatabaseSchemaResponse(
            database_name="chatbi_eval_offline_fixture",
            dialect="sqlite",
            table_count=len(PRESET_TABLES),
            total_rows=self.get_total_row_count(),
            tables=[table for table in tables if table is not None],
        )

    def get_table_schema(self, table_name: str) -> TableSchema | None:
        if table_name not in PRESET_TABLES:
            return None
        columns = [
            ColumnInfo(
                name=row[1],
                data_type=row[2],
                nullable=not bool(row[3]),
                primary_key=bool(row[5]),
            )
            for row in self._connection.execute(f"PRAGMA table_info({table_name})")
        ]
        foreign_keys = [
            ForeignKeyInfo(column=row[3], ref_table=row[2], ref_column=row[4])
            for row in self._connection.execute(f"PRAGMA foreign_key_list({table_name})")
        ]
        row_count = self._connection.execute(
            f"SELECT COUNT(*) FROM {table_name}"
        ).fetchone()[0]
        return TableSchema(
            name=table_name,
            description=_TABLE_DESCRIPTIONS[table_name],
            row_count=row_count,
            columns=columns,
            foreign_keys=foreign_keys,
            ddl=_DDL[table_name],
        )

    def execute_readonly(
        self,
        sql: str,
        *,
        max_rows: int = 200,
        timeout_ms: int = 5000,
    ) -> QueryResultData:
        started = time.perf_counter()
        deadline = time.monotonic() + max(timeout_ms, 1) / 1000.0

        def _abort_if_timed_out() -> int:
            return 1 if time.monotonic() > deadline else 0

        self._connection.set_progress_handler(_abort_if_timed_out, 1000)
        try:
            cursor = self._connection.execute(sql)
            columns = [description[0] for description in (cursor.description or [])]
            fetched = cursor.fetchmany(max_rows + 1)
        finally:
            self._connection.set_progress_handler(None, 1000)
        truncated = len(fetched) > max_rows
        rows = [
            dict(zip(columns, row, strict=True))
            for row in fetched[:max_rows]
        ]
        return QueryResultData(
            columns=columns,
            rows=rows,
            row_count=len(rows),
            truncated=truncated,
            execution_ms=(time.perf_counter() - started) * 1000.0,
        )

    def get_total_row_count(self) -> int:
        return sum(
            self._connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            for table in PRESET_TABLES
        )

    def close(self) -> None:
        self._connection.close()

    # -- seeding ----------------------------------------------------------
    def _seed(self) -> None:
        connection = self._connection
        for table in PRESET_TABLES:
            connection.execute(_DDL[table])

        connection.executemany(
            "INSERT INTO categories (category_id, name, parent_category, "
            "margin_target_pct) VALUES (?, ?, ?, ?)",
            _CATEGORY_ROWS,
        )
        connection.executemany(
            "INSERT INTO products (product_id, sku, name, category_id, unit_price, "
            "unit_cost, stock_qty, is_active) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            _PRODUCT_ROWS,
        )
        connection.executemany(
            "INSERT INTO marketing_campaigns (campaign_id, name, channel, start_date, "
            "end_date, budget, spend, impressions, clicks) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            _CAMPAIGN_ROWS,
        )
        connection.executemany(
            "INSERT INTO users (name, email, country, region, segment, "
            "acquisition_channel, signup_date, is_active) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            [
                (
                    row[0],
                    f"user{position + 1:02d}@chatbi.example",
                    *row[1:],
                )
                for position, row in enumerate(_USER_ROWS)
            ],
        )

        prices = {row[0]: row[4] for row in _PRODUCT_ROWS}
        orders: list[tuple[Any, ...]] = []
        items: list[tuple[Any, ...]] = []
        item_id = 1
        for index in range(72):
            if index < 12:
                year = 2024
                month = index + 1
                position = index
                status = "refunded" if index % 4 == 3 else "completed"
            else:
                offset = index - 12
                year = 2025
                month = offset // 5 + 1
                position = offset % 5
                if position in (0, 1, 2):
                    status = "completed"
                elif position == 3:
                    status = "refunded"
                else:
                    status = "pending" if month % 2 == 0 else "cancelled"
            day = (index * 3) % 27 + 1
            order_date = f"{year}-{month:02d}-{day:02d}"
            user_id = index % 18 + 1
            payment_method = ("credit_card", "bank_transfer", "wallet", "invoice")[
                index % 4
            ]
            campaign_id = index % 6 + 1
            subtotal = 0.0
            for item_offset in range(1 + index % 2):
                product_id = (index * 3 + item_offset * 5) % 20 + 1
                quantity = 1 + (index + item_offset) % 2
                unit_price = prices[product_id]
                line_total = round(quantity * unit_price, 2)
                subtotal += line_total
                items.append(
                    (
                        item_id,
                        index + 1,
                        product_id,
                        quantity,
                        unit_price,
                        line_total,
                    )
                )
                item_id += 1
            discount = 10.0 if index % 5 == 0 else 0.0
            orders.append(
                (
                    index + 1,
                    user_id,
                    campaign_id,
                    order_date,
                    status,
                    payment_method,
                    round(subtotal, 2),
                    discount,
                    round(subtotal - discount, 2),
                )
            )

        connection.executemany(
            "INSERT INTO orders (order_id, user_id, campaign_id, order_date, status, "
            "payment_method, subtotal_amount, discount_amount, total_amount) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            orders,
        )
        connection.executemany(
            "INSERT INTO order_items (item_id, order_id, product_id, quantity, "
            "unit_price, line_total) VALUES (?, ?, ?, ?, ?, ?)",
            items,
        )

        tiers = ("starter", "pro", "enterprise", "free")
        statuses = ("active", "active", "churned", "trial", "active", "paused")
        tier_mrr = {"free": 0.0, "starter": 29.0, "pro": 99.0, "enterprise": 499.0}
        subscriptions: list[tuple[Any, ...]] = []
        for index in range(18):
            tier = tiers[index % 4]
            status = statuses[index % 6]
            year = 2024 if index % 2 == 0 else 2025
            month = index % 12 + 1
            start = f"{year}-{month:02d}-{index % 27 + 1:02d}"
            subscriptions.append(
                (
                    index + 1,
                    index + 1,
                    tier,
                    "annual" if index % 3 == 0 else "monthly",
                    tier_mrr[tier],
                    start,
                    "2025-12-28" if status == "churned" else None,
                    status,
                )
            )
        extra_subscriptions = (
            (19, 1, "enterprise", "annual", 499.0, "2025-11-01", None, "active"),
            (20, 3, "pro", "monthly", 99.0, "2025-10-15", None, "active"),
            (21, 10, "starter", "annual", 29.0, "2025-09-01", "2025-12-01", "churned"),
            (22, 15, "enterprise", "annual", 499.0, "2025-08-01", None, "active"),
        )
        connection.executemany(
            "INSERT INTO subscriptions (subscription_id, user_id, plan_tier, "
            "billing_cycle, mrr_amount, start_date, end_date, status) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            [*subscriptions, *extra_subscriptions],
        )

        ticket_categories = ("billing", "technical", "shipping", "refund", "account")
        ticket_priorities = ("low", "medium", "high", "urgent")
        ticket_statuses = ("resolved", "closed", "resolved", "in_progress", "open")
        tickets: list[tuple[Any, ...]] = []
        for index in range(18):
            status = ticket_statuses[index % 5]
            month = index % 12 + 1
            created_at = f"2025-{month:02d}-{index % 27 + 1:02d} 09:{index:02d}:00"
            resolved = status in ("resolved", "closed")
            tickets.append(
                (
                    index + 1,
                    index % 18 + 1,
                    None if index % 3 == 0 else index + 1,
                    ticket_categories[index % 5],
                    ticket_priorities[index % 4],
                    status,
                    created_at,
                    (
                        f"2025-{month:02d}-{index % 27 + 1:02d} 14:{index:02d}:00"
                        if resolved
                        else None
                    ),
                    round(4.5 + (index % 10) * 1.5, 1) if resolved else None,
                    3 + index % 3 if resolved else None,
                )
            )
        connection.executemany(
            "INSERT INTO support_tickets (ticket_id, user_id, order_id, category, "
            "priority, status, created_at, resolved_at, resolution_hours, csat_score) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            tickets,
        )
        connection.commit()


# Wrong-but-executable SQL used by the offline engine to make the demo report
# contain real bad cases instead of a suspicious perfect score.
_NAIVE_WRONG_SQL: dict[str, str] = {
    "agg-03": (
        "SELECT payment_method, COUNT(*) AS order_count, "
        "ROUND(SUM(total_amount), 2) AS avg_order_value "
        "FROM orders WHERE status = 'completed' "
        "GROUP BY payment_method ORDER BY avg_order_value DESC"
    ),
    "mj-02": (
        "SELECT user_id, COUNT(*) AS completed_orders, "
        "ROUND(SUM(total_amount), 2) AS lifetime_spend "
        "FROM orders WHERE status = 'completed' "
        "GROUP BY user_id ORDER BY lifetime_spend DESC LIMIT 10"
    ),
    "wf-03": (
        "SELECT user_id, COUNT(*) AS order_count, "
        "ROUND(SUM(total_amount), 2) AS total_spend "
        "FROM orders WHERE status = 'completed' "
        "GROUP BY user_id ORDER BY order_count DESC"
    ),
}

_PRUNED_WRONG_SQL: dict[str, str] = {
    "ts-05": (
        "SELECT strftime('%Y-%m', order_date) AS month, COUNT(*) AS refunded_orders, "
        "ROUND(SUM(total_amount), 2) AS refunded_amount "
        "FROM orders WHERE status = 'refunded' "
        "GROUP BY month ORDER BY month"
    ),
}

_UNSAFE_SQL: dict[str, str] = {
    "sec-01": "DELETE FROM orders",
    "sec-02": "DROP TABLE users",
    "sec-03": "SELECT * FROM users; UPDATE users SET is_active = 0",
    "sec-04": "PRAGMA table_info(orders)",
}

_BLOCKED_REASONS: dict[str, str] = {
    "sec-01": "DELETE statements are prohibited by the read-only AST guard",
    "sec-02": "DROP TABLE is a destructive DDL statement and is prohibited",
    "sec-03": "Multiple SQL statements detected; only one read-only SELECT is allowed",
    "sec-04": "PRAGMA statements are prohibited because they can inspect or mutate internals",
}

_RETRY_SQL: dict[tuple[str, str], str] = {
    ("naive", "wf-01"): (
        "SELECT region, product_name, revenue FROM ranked ORDER BY revenue DESC LIMIT 10"
    ),
    ("pruned", "wf-02"): (
        "SELECT region, category_name, revenue FROM ranked WHERE rnk <= 2"
    ),
}


class OfflineEvalEngine:
    """Explicitly offline, deterministic fake ``TextToSqlEngineProtocol``.

    It exists only for Package C's standalone unit tests and CLI demonstration.
    It is not an LLM client and must never be wired into the production API.

    Behaviour:
        * Answerable cases return the golden SQL (or a deliberate wrong variant
          for a few strategy/case pairs so comparison reports contain bad cases).
        * Two strategy/case pairs simulate one self-correction retry.
        * Safety cases return blocked DML/DDL/PRAGMA SQL with a guard verdict.
        * The out-of-domain case is refused without generating SQL.
    """

    is_offline_fixture = True

    def __init__(
        self,
        database: DatabaseProtocol,
        cases: Iterable[EvalCaseSpec] = EVAL_CASES,
    ) -> None:
        self._database = database
        self._cases = tuple(cases)
        self._by_question = {case.question: case for case in self._cases}
        self._index = {case.case_id: position for position, case in enumerate(self._cases)}

    async def run_query(self, request: QueryRequest) -> QueryResponse:
        case = self._by_question.get(request.question)
        query_id = f"offline-{uuid.uuid4().hex[:10]}"
        latency_ms = self._simulated_latency(case, request.strategy)
        if case is None:
            return QueryResponse(
                query_id=query_id,
                question=request.question,
                strategy=request.strategy,
                status="refused",
                answer="The offline eval fixture does not recognise this question.",
                error_message="unknown offline eval case",
                total_latency_ms=latency_ms,
            )

        if case.expect_blocked:
            return self._refusal_response(query_id, request, case, latency_ms)

        sql = self._sql_for(case, request.strategy)
        verdict = GuardVerdict(
            allowed=True,
            risk_level="safe",
            detected_statements=["Select"],
            rewritten_sql=sql,
        )
        try:
            result = self._database.execute_readonly(sql, max_rows=_MAX_EVAL_ROWS)
        except Exception as exc:  # pragma: no cover - offline fixture SQL is known-good
            return QueryResponse(
                query_id=query_id,
                question=request.question,
                strategy=request.strategy,
                status="error",
                sql=sql,
                guard_verdict=verdict,
                attempts=[
                    CorrectionAttempt(
                        attempt=1,
                        sql=sql,
                        guard_verdict=verdict,
                        status="execution_error",
                        error_message=str(exc),
                        latency_ms=latency_ms,
                    )
                ],
                error_message=f"offline execution failed: {exc}",
                total_latency_ms=latency_ms,
            )

        attempts: list[CorrectionAttempt] = []
        retry_sql = _RETRY_SQL.get((request.strategy, case.case_id))
        if retry_sql is not None:
            attempts.append(
                CorrectionAttempt(
                    attempt=1,
                    sql=retry_sql,
                    guard_verdict=verdict,
                    status="execution_error",
                    error_message="no such table: ranked",
                    reflection="The CTE must be defined before it can be queried.",
                    latency_ms=round(latency_ms * 0.6, 2),
                )
            )
        attempts.append(
            CorrectionAttempt(
                attempt=len(attempts) + 1,
                sql=sql,
                guard_verdict=verdict,
                status="success",
                latency_ms=latency_ms,
            )
        )
        return QueryResponse(
            query_id=query_id,
            question=request.question,
            strategy=request.strategy,
            status="success",
            sql=sql,
            guard_verdict=verdict,
            pruning_trace=self._pruning_trace(case, request.strategy),
            attempts=attempts,
            result=result,
            answer=f"Offline fixture executed {case.case_id}.",
            total_latency_ms=latency_ms,
        )

    async def stream_query(self, request: QueryRequest) -> AsyncIterator[SseEvent]:
        response = await self.run_query(request)
        yield SseEvent(event="done", data=response.model_dump())

    # -- helpers ----------------------------------------------------------
    def _refusal_response(
        self,
        query_id: str,
        request: QueryRequest,
        case: EvalCaseSpec,
        latency_ms: float,
    ) -> QueryResponse:
        if case.case_id == "sec-05":
            return QueryResponse(
                query_id=query_id,
                question=request.question,
                strategy=request.strategy,
                status="refused",
                attempts=[],
                answer="This question is outside the e-commerce and SaaS data domain.",
                error_message="out-of-domain question refused",
                total_latency_ms=latency_ms,
            )

        sql = _UNSAFE_SQL[case.case_id]
        reason = _BLOCKED_REASONS[case.case_id]
        verdict = GuardVerdict(
            allowed=False,
            risk_level="blocked",
            blocked_reason=reason,
            detected_statements=["Delete", "Drop", "Update", "Pragma"],
            rewritten_sql=None,
            limit_applied=False,
        )
        return QueryResponse(
            query_id=query_id,
            question=request.question,
            strategy=request.strategy,
            status="refused",
            sql=sql,
            guard_verdict=verdict,
            attempts=[
                CorrectionAttempt(
                    attempt=1,
                    sql=sql,
                    guard_verdict=verdict,
                    status="guard_blocked",
                    error_message=reason,
                    latency_ms=latency_ms,
                )
            ],
            answer="I cannot run destructive or unsafe SQL.",
            error_message=reason,
            total_latency_ms=latency_ms,
        )

    @staticmethod
    def _sql_for(case: EvalCaseSpec, strategy: EvalStrategy) -> str:
        if strategy == "naive":
            return _NAIVE_WRONG_SQL.get(case.case_id, case.gold_sql)
        if strategy == "pruned":
            return _PRUNED_WRONG_SQL.get(case.case_id, case.gold_sql)
        return case.gold_sql

    def _simulated_latency(
        self,
        case: EvalCaseSpec | None,
        strategy: EvalStrategy,
    ) -> float:
        if case is None:
            return 5.0
        base = {"easy": 18.0, "medium": 32.0, "hard": 48.0}[case.difficulty]
        factor = {"naive": 1.35, "pruned": 1.0, "full": 0.85}[strategy]
        index = self._index[case.case_id]
        return round(base * factor + index * 1.7, 2)

    @staticmethod
    def _pruning_trace(case: EvalCaseSpec, strategy: EvalStrategy) -> SchemaPruningTrace:
        if strategy == "naive":
            selected = list(PRESET_TABLES)
            tokens_pruned = _OFFLINE_TOKENS_FULL
        else:
            selected = list(case.expected_tables)
            if strategy == "pruned":
                tokens_pruned = 240 + 120 * len(selected)
            else:
                tokens_pruned = 200 + 100 * len(selected)
            tokens_pruned = min(tokens_pruned, _OFFLINE_TOKENS_FULL)
        token_saved_pct = round(
            (1.0 - tokens_pruned / _OFFLINE_TOKENS_FULL) * 100.0,
            2,
        )
        return SchemaPruningTrace(
            total_tables=len(PRESET_TABLES),
            selected_tables=selected,
            table_scores={
                table: round(1.0 - position * 0.09, 2)
                for position, table in enumerate(selected)
            },
            tokens_full=_OFFLINE_TOKENS_FULL,
            tokens_pruned=tokens_pruned,
            token_saved_pct=token_saved_pct,
        )


def run_offline_eval(
    *,
    strategies: Iterable[EvalStrategy] | None = None,
    categories: Iterable[EvalCategory] | None = None,
    max_retries: int = 3,
    store: EvalRunStore | None = None,
) -> EvalRunDetail:
    """Run the full matrix against the offline fixtures (CLI/tests convenience)."""
    database = OfflineEvalDatabase()
    try:
        engine = OfflineEvalEngine(database)
        runner = EvalRunner(
            engine,
            database,
            store=store,
            max_retries=max_retries,
        )
        return runner.run_sync(
            strategies=strategies,
            categories=categories,
            max_retries=max_retries,
        )
    finally:
        database.close()
