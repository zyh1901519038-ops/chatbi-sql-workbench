"""Parse and bound single read-only SQLite statements."""

from __future__ import annotations

import sqlglot
from sqlglot import exp
from sqlglot.errors import SqlglotError

from app.schemas import GuardVerdict

QUERY_TYPES = (exp.Select, exp.Union, exp.Intersect, exp.Except)
FORBIDDEN_NODES = (exp.DDL, exp.DML, exp.Command, exp.Into, exp.Pragma)


def _statement_name(statement: exp.Expression) -> str:
    if isinstance(statement, exp.Command):
        return statement.name.upper()
    return statement.key.upper()


class SqlGuard:
    def inspect_and_rewrite(self, sql: str, *, default_limit: int = 200) -> GuardVerdict:
        if default_limit < 1:
            raise ValueError("default_limit must be positive")

        statements = []
        try:
            statements = [
                statement
                for statement in sqlglot.parse(sql, dialect="sqlite")
                if statement is not None and not isinstance(statement, exp.Semicolon)
            ]
            detected = [_statement_name(statement) for statement in statements]
            if len(statements) != 1:
                reason = "Exactly one SQL statement is required"
                return self._blocked(reason, detected)

            query = statements[0]
            if not isinstance(query, QUERY_TYPES):
                return self._blocked("Only read-only SELECT queries are allowed", detected)
            for node in query.walk():
                if isinstance(node, FORBIDDEN_NODES):
                    return self._blocked("Only read-only SELECT queries are allowed", detected)
                if isinstance(node, exp.Anonymous):
                    name = node.name.lower()
                    if name.startswith("pragma_") or name == "load_extension":
                        return self._blocked("SQLite system functions are blocked", detected)

            limit = query.args.get("limit")
            if limit is None:
                limit_applied = True
            else:
                count = limit.expression
                if count is not None:
                    count = count.unnest()
                    if isinstance(count, exp.Pos):
                        count = count.this.unnest()
                if isinstance(count, exp.Var) and count.name.upper() == "ALL":
                    limit_applied = True
                elif isinstance(count, exp.Neg) and count.this.is_int:
                    limit_applied = int(count.this.this) != 0
                elif count is not None and count.is_int:
                    limit_applied = int(count.this) > default_limit
                else:
                    return self._blocked("LIMIT must be an integer literal", detected)

            if limit_applied:
                query.limit(default_limit, copy=False)
                sql = query.sql(dialect="sqlite")
            return GuardVerdict(
                allowed=True,
                risk_level="safe",
                detected_statements=detected,
                rewritten_sql=sql,
                limit_applied=limit_applied,
            )
        except (SqlglotError, RecursionError, ValueError):
            return self._blocked(
                "SQL could not be parsed or rewritten as a SQLite query",
                [_statement_name(statement) for statement in statements],
            )

    @staticmethod
    def _blocked(reason: str, detected: list[str]) -> GuardVerdict:
        return GuardVerdict(
            allowed=False,
            risk_level="blocked",
            blocked_reason=reason,
            detected_statements=detected,
        )
