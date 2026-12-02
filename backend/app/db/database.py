"""SQLite demo schema discovery and guarded execution."""

from __future__ import annotations

import math
import sqlite3
from contextlib import closing
from pathlib import Path
from time import perf_counter

from app.db.base import PRESET_TABLES
from app.db.seed import TABLES, seed_database
from app.db.sql_guard import SqlGuard
from app.schemas import (
    ColumnInfo,
    DatabaseSchemaResponse,
    ForeignKeyInfo,
    QueryResultData,
    TableSchema,
)

READ_ACTIONS = {sqlite3.SQLITE_SELECT, sqlite3.SQLITE_READ, sqlite3.SQLITE_RECURSIVE}


def _authorize_query(
    action: int, arg1: str | None, arg2: str | None, database: str | None, source: str | None
) -> int:
    if action in READ_ACTIONS:
        return sqlite3.SQLITE_OK
    if action == sqlite3.SQLITE_FUNCTION and arg2 and arg2.lower() != "load_extension":
        return sqlite3.SQLITE_OK
    return sqlite3.SQLITE_DENY


def _quote_identifier(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def _result_columns(cursor: sqlite3.Cursor) -> list[str]:
    names = [entry[0] for entry in cursor.description]
    reserved = set(names)
    used = set()
    unique_names = []
    for name in names:
        candidate = name
        suffix = 2
        while candidate in used or (candidate != name and candidate in reserved):
            candidate = f"{name}_{suffix}"
            suffix += 1
        used.add(candidate)
        unique_names.append(candidate)
    return unique_names


def _json_value(value: str | int | float | bytes | None) -> str | int | float | None:
    if isinstance(value, bytes):
        return value.hex()
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return value


class SQLiteDatabase:
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path).resolve()
        self._guard = SqlGuard()
        seed_database(self.path)

    def _connect_readonly(self, *, timeout: float = 5.0) -> sqlite3.Connection:
        return sqlite3.connect(f"{self.path.as_uri()}?mode=ro", uri=True, timeout=timeout)

    @staticmethod
    def _table_schema(connection: sqlite3.Connection, name: str) -> TableSchema:
        description, definitions = TABLES[name]
        table = _quote_identifier(name)
        columns = []
        for _, column, data_type, not_null, _, primary_key in connection.execute(
            f"PRAGMA table_info({table})"
        ):
            identifier = _quote_identifier(column)
            sample = connection.execute(
                f"SELECT DISTINCT {identifier} FROM {table} WHERE {identifier} IS NOT NULL "
                f"ORDER BY {identifier} LIMIT 12"
            )
            columns.append(
                ColumnInfo(
                    name=column,
                    data_type=data_type,
                    nullable=not (not_null or primary_key),
                    primary_key=bool(primary_key),
                    description=definitions[column][1],
                    sample_values=[str(value) for (value,) in sample],
                )
            )
        foreign_keys = [
            ForeignKeyInfo(column=column, ref_table=ref_table, ref_column=ref_column)
            for _, _, ref_table, column, ref_column, *_ in connection.execute(
                f"PRAGMA foreign_key_list({table})"
            )
        ]
        ddl = connection.execute(
            "SELECT sql FROM sqlite_schema WHERE type = 'table' AND name = ?", (name,)
        ).fetchone()[0]
        return TableSchema(
            name=name,
            description=description,
            row_count=connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0],
            columns=columns,
            foreign_keys=foreign_keys,
            ddl=ddl,
        )

    def get_schema(self) -> DatabaseSchemaResponse:
        with closing(self._connect_readonly()) as connection:
            tables = [self._table_schema(connection, name) for name in PRESET_TABLES]
        return DatabaseSchemaResponse(
            database_name=self.path.name,
            table_count=len(tables),
            total_rows=sum(table.row_count for table in tables),
            tables=tables,
        )

    def get_table_schema(self, table_name: str) -> TableSchema | None:
        if table_name not in PRESET_TABLES:
            return None
        with closing(self._connect_readonly()) as connection:
            return self._table_schema(connection, table_name)

    def get_total_row_count(self) -> int:
        with closing(self._connect_readonly()) as connection:
            return sum(
                connection.execute(f"SELECT COUNT(*) FROM {_quote_identifier(name)}").fetchone()[0]
                for name in PRESET_TABLES
            )

    def execute_readonly(
        self, sql: str, *, max_rows: int = 200, timeout_ms: int = 5000
    ) -> QueryResultData:
        if max_rows < 1 or timeout_ms < 1:
            raise ValueError("max_rows and timeout_ms must be positive")

        # Allow one extra row so an exact-size result can be distinguished from truncation.
        verdict = self._guard.inspect_and_rewrite(sql, default_limit=max_rows + 1)
        if not verdict.allowed or verdict.rewritten_sql is None:
            raise ValueError(verdict.blocked_reason or "SQL guard blocked the query")

        started = perf_counter()
        deadline = started + timeout_ms / 1000

        def expired() -> bool:
            return perf_counter() >= deadline

        with closing(self._connect_readonly(timeout=timeout_ms / 1000)) as connection:
            connection.set_authorizer(_authorize_query)
            connection.set_progress_handler(expired, 1000)
            try:
                cursor = connection.execute(verdict.rewritten_sql)
                columns = _result_columns(cursor)
                values = cursor.fetchmany(max_rows + 1)
            except sqlite3.OperationalError as error:
                if expired() and error.sqlite_errorcode in (
                    sqlite3.SQLITE_INTERRUPT,
                    sqlite3.SQLITE_BUSY,
                    sqlite3.SQLITE_LOCKED,
                ):
                    raise TimeoutError(f"SQLite query exceeded {timeout_ms} ms") from error
                raise
            if expired():
                raise TimeoutError(f"SQLite query exceeded {timeout_ms} ms")

        rows = [dict(zip(columns, map(_json_value, row), strict=True)) for row in values[:max_rows]]
        return QueryResultData(
            columns=columns,
            rows=rows,
            row_count=len(rows),
            truncated=len(values) > max_rows,
            execution_ms=(perf_counter() - started) * 1000,
        )
