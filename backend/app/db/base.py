"""Frozen database and SQL security guard protocols for Phase 1 Package A."""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from app.schemas import DatabaseSchemaResponse, GuardVerdict, QueryResultData, TableSchema

PRESET_TABLES: tuple[str, ...] = (
    "users",
    "categories",
    "products",
    "orders",
    "order_items",
    "subscriptions",
    "support_tickets",
    "marketing_campaigns",
)


@runtime_checkable
class SqlGuardProtocol(Protocol):
    """AST-based SQL security guard contract (implemented by Package A)."""

    def inspect_and_rewrite(self, sql: str, *, default_limit: int = 200) -> GuardVerdict:
        """Inspect raw SQL via AST, reject unsafe statements, and apply LIMIT if needed."""
        ...


@runtime_checkable
class DatabaseProtocol(Protocol):
    """Read-only SQLite database access contract (implemented by Package A)."""

    def get_schema(self) -> DatabaseSchemaResponse:
        """Return full metadata for all preset tables."""
        ...

    def get_table_schema(self, table_name: str) -> TableSchema | None:
        """Return metadata for a single table, or None if not found."""
        ...

    def execute_readonly(
        self,
        sql: str,
        *,
        max_rows: int = 200,
        timeout_ms: int = 5000,
    ) -> QueryResultData:
        """Execute a validated read-only SQL query and return structured rows."""
        ...

    def get_total_row_count(self) -> int:
        """Return total number of rows across all preset tables."""
        ...
