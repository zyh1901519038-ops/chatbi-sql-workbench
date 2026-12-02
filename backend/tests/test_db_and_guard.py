"""Package A contract, seeded-data integrity, and read-only execution tests."""

import hashlib
import sqlite3
from contextlib import closing

import pytest

from app.db.base import PRESET_TABLES, DatabaseProtocol, SqlGuardProtocol
from app.db.database import SQLiteDatabase
from app.db.seed import seed_database
from app.db.sql_guard import SqlGuard


@pytest.fixture(scope="module")
def db(tmp_path_factory):
    return SQLiteDatabase(tmp_path_factory.mktemp("demo") / "commerce #1.db")


def test_seed_is_deterministic_and_idempotent(db, tmp_path):
    assert isinstance(db, DatabaseProtocol)
    other_path = tmp_path / "second.db"
    seed_database(other_path)
    original = hashlib.sha256(db.path.read_bytes()).digest()
    seed_database(db.path)
    assert hashlib.sha256(db.path.read_bytes()).digest() == original
    assert hashlib.sha256(other_path.read_bytes()).digest() == original
    schema = db.get_schema()
    assert tuple(table.name for table in schema.tables) == PRESET_TABLES
    assert schema.table_count == 8
    assert schema.total_rows == db.get_total_row_count() > 2000
    assert all(table.row_count > 0 for table in schema.tables)
    with closing(db._connect_readonly()) as connection:
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []


def test_orders_cover_every_month_and_match_line_totals(db):
    result = db.execute_readonly(
        "SELECT substr(order_date, 1, 7) AS month, COUNT(*) AS orders "
        "FROM orders GROUP BY month ORDER BY month"
    )
    assert [row["month"] for row in result.rows] == [
        f"{year}-{month:02}" for year in (2025, 2026) for month in range(1, 13)
    ]
    assert all(row["orders"] >= 50 for row in result.rows)
    result = db.execute_readonly(
        """
        SELECT COUNT(*) AS mismatches
        FROM orders o JOIN users u USING (user_id)
        LEFT JOIN (
            SELECT order_id, SUM(line_total) AS net, SUM(discount_amount) AS discount
            FROM order_items GROUP BY order_id
        ) totals USING (order_id)
        WHERE totals.net IS NULL OR ABS(o.total_amount - totals.net) > 0.005
            OR ABS(o.discount_amount - totals.discount) > 0.005
            OR ABS(o.subtotal_amount - totals.net - totals.discount) > 0.005
            OR o.order_date < u.signup_date OR o.region <> u.region
        """
    )
    assert result.rows == [{"mismatches": 0}]


def test_campaign_attribution_matches_completed_orders(db):
    result = db.execute_readonly(
        """
        SELECT c.campaign_id
        FROM marketing_campaigns c LEFT JOIN orders o
        ON c.campaign_id = o.campaign_id AND o.status = 'completed'
        GROUP BY c.campaign_id
        HAVING c.conversion_orders <> COUNT(o.order_id)
            OR ABS(c.roi - ROUND((COALESCE(SUM(o.total_amount), 0) - c.spend) / c.spend, 4))
                > 0.00001
        """
    )
    assert result.rows == []


def test_foreign_key_joins(db):
    result = db.execute_readonly(
        """
        SELECT c.name AS category, SUM(i.line_total) AS revenue
        FROM order_items i JOIN products p USING (product_id)
        JOIN categories c USING (category_id) JOIN orders o USING (order_id)
        WHERE o.status = 'completed'
        GROUP BY c.category_id ORDER BY c.name
        """
    )
    assert result.columns == ["category", "revenue"]
    assert [row["category"] for row in result.rows] == [
        "Accessories",
        "Cloud Credits",
        "Electronics",
        "Home & Office",
        "SaaS Tools",
        "Wearables",
    ]
    assert all(row["revenue"] > 0 for row in result.rows)


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT 1; DROP TABLE users",
        "SELECT 1; SELECT 2",
        "DROP TABLE users",
        "DELETE FROM users",
        "UPDATE users SET is_active = 0",
        "INSERT INTO categories VALUES (99, 'New', NULL, 0.2)",
        "REPLACE INTO categories VALUES (1, 'New', NULL, 0.2)",
        "ALTER TABLE users ADD COLUMN example INT",
        "CREATE TABLE example (id INTEGER)",
        "TRUNCATE TABLE users",
        "ATTACH DATABASE 'example.db' AS example",
        "DETACH DATABASE example",
        "PRAGMA table_info(users)",
        "VACUUM",
        "REINDEX",
        "WITH candidates AS (SELECT user_id FROM users) DELETE FROM users",
        "SELECT * FROM pragma_table_info('users')",
        "SELECT 1 INTO example",
        "BEGIN",
        "SELECT FROM",
        "-- no statement",
    ],
)
def test_guard_rejects_non_readonly_or_invalid_sql(sql):
    guard = SqlGuard()
    assert isinstance(guard, SqlGuardProtocol)
    verdict = guard.inspect_and_rewrite(sql)
    assert not verdict.allowed
    assert verdict.risk_level == "blocked"
    assert verdict.blocked_reason
    assert not verdict.limit_applied
    assert verdict.rewritten_sql is None


def test_guard_reports_all_detected_statements():
    verdict = SqlGuard().inspect_and_rewrite("SELECT 1; DROP TABLE users")
    assert verdict.detected_statements == ["SELECT", "DROP"]


@pytest.mark.parametrize(
    ("sql", "statement"),
    [
        (
            "WITH sales AS (SELECT * FROM orders) "
            "SELECT ROW_NUMBER() OVER (ORDER BY sales.order_id) AS row_num "
            "FROM sales JOIN users USING (user_id) ORDER BY row_num LIMIT 3",
            "SELECT",
        ),
        ("SELECT 'DROP; TABLE' AS phrase UNION ALL SELECT 'PRAGMA'; -- trailing comment", "UNION"),
        (
            "WITH RECURSIVE n(x) AS (SELECT 1 UNION ALL SELECT x+1 FROM n WHERE x<3) "
            "SELECT x FROM n",
            "SELECT",
        ),
        ("SELECT 1 INTERSECT SELECT 1", "INTERSECT"),
    ],
)
def test_guard_and_executor_accept_readonly_queries(db, sql, statement):
    verdict = SqlGuard().inspect_and_rewrite(sql)
    assert verdict.allowed
    assert verdict.detected_statements == [statement]
    assert db.execute_readonly(sql).row_count > 0


@pytest.mark.parametrize(
    ("suffix", "rewritten", "changed"),
    [
        ("", "LIMIT 200", True),
        (" LIMIT 5000 OFFSET 32", "LIMIT 200 OFFSET 32", True),
        (" LIMIT 32, 5000", "LIMIT 200 OFFSET 32", True),
        (" LIMIT -1", "LIMIT 200", True),
        (" LIMIT (5000)", "LIMIT 200", True),
        (" LIMIT 200", "LIMIT 200", False),
        (" LIMIT 3", "LIMIT 3", False),
        (" LIMIT 0", "LIMIT 0", False),
    ],
)
def test_guard_injects_or_clamps_top_level_limit(suffix, rewritten, changed):
    verdict = SqlGuard().inspect_and_rewrite(f"SELECT * FROM users{suffix}")
    assert verdict.allowed
    assert verdict.limit_applied is changed
    assert verdict.rewritten_sql == f"SELECT * FROM users {rewritten}"


def test_execute_reports_actual_truncation(db):
    result = db.execute_readonly("SELECT user_id FROM users ORDER BY user_id", max_rows=2)
    assert result.rows == [{"user_id": 1}, {"user_id": 2}]
    assert result.row_count == 2
    assert result.truncated
    assert result.execution_ms >= 0
    exact = db.execute_readonly("SELECT user_id FROM users LIMIT 2", max_rows=2)
    assert exact.row_count == 2
    assert not exact.truncated
    small = db.execute_readonly("SELECT user_id FROM users WHERE user_id < 3", max_rows=2)
    assert small.row_count == 2
    assert not small.truncated
    empty = db.execute_readonly("SELECT user_id FROM users LIMIT 0", max_rows=2)
    assert empty.columns == ["user_id"]
    assert empty.rows == []
    assert not empty.truncated


def test_execute_preserves_duplicate_columns_and_serializes_blobs(db):
    result = db.execute_readonly("SELECT 1 AS id, 2 AS id, 3 AS id_2, X'4142' AS token")
    assert result.columns == ["id", "id_3", "id_2", "token"]
    assert result.rows == [{"id": 1, "id_3": 2, "id_2": 3, "token": "4142"}]


def test_execute_enforces_guard_and_sqlite_connection_is_readonly(db):
    with pytest.raises(ValueError, match="Only read-only SELECT"):
        db.execute_readonly("DELETE FROM users")
    with closing(db._connect_readonly()) as connection:
        with pytest.raises(sqlite3.OperationalError, match="readonly"):
            connection.execute("DELETE FROM users")
    assert db.get_table_schema("users").row_count == 500


def test_progress_handler_interrupts_long_query(db):
    with pytest.raises(TimeoutError, match="SQLite query exceeded"):
        db.execute_readonly(
            "SELECT COUNT(*) FROM order_items a CROSS JOIN order_items b CROSS JOIN order_items c",
            timeout_ms=20,
        )
    assert db.execute_readonly("SELECT 1 AS ready").rows == [{"ready": 1}]


def test_schema_metadata(db):
    schema = db.get_schema()
    assert schema.database_name == db.path.name
    assert schema.dialect == "sqlite"
    assert db.get_table_schema("missing") is None
    for table in schema.tables:
        assert " / " in table.description
        assert table.ddl.startswith(f"CREATE TABLE {table.name}")
        assert all(column.description for column in table.columns)
        keys = [column for column in table.columns if column.primary_key]
        assert len(keys) == 1 and not keys[0].nullable
    orders = db.get_table_schema("orders")
    assert orders == next(table for table in schema.tables if table.name == "orders")
    assert {(fk.column, fk.ref_table, fk.ref_column) for fk in orders.foreign_keys} == {
        ("user_id", "users", "user_id"),
        ("campaign_id", "marketing_campaigns", "campaign_id"),
    }
    columns = {column.name: column for column in orders.columns}
    assert columns["status"].sample_values == ["cancelled", "completed", "pending", "refunded"]
    assert columns["campaign_id"].nullable
    assert columns["total_amount"].data_type == "REAL"
