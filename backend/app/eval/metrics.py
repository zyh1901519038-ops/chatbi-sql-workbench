"""Execution Accuracy (EX) and evaluation summary metrics.

The grader follows the Spider execution-accuracy style: the generated SQL result
set and the golden SQL result set are equal when they contain the same rows as
multisets, independent of column order and aliases, with numeric values compared
using an absolute tolerance of ``1e-4``.

Result rows in ``QueryResultData`` are dictionaries, so column names are
discarded deliberately: only the values in each row are compared. This makes
``SELECT a, b`` and ``SELECT b AS x, a AS y`` equivalent, matching the frozen
Package C requirement "列顺序无关".
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping, Sequence
from typing import Any

from app.schemas import EvalCaseResult, EvalStrategySummary

__all__ = [
    "FLOAT_TOLERANCE",
    "compute_strategy_summary",
    "percentile",
    "result_rows_equal",
    "query_results_equal",
]

FLOAT_TOLERANCE = 1e-4

RowLike = Mapping[str, Any] | Sequence[Any] | Any


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _cell_values(row: RowLike) -> list[Any]:
    """Flatten a result row to an order-insensitive collection of cells."""
    if isinstance(row, Mapping):
        return list(row.values())
    if isinstance(row, (list, tuple)):
        return list(row)
    return [row]


def _cell_equal(left: Any, right: Any, tolerance: float) -> bool:
    """Compare two cells, honoring the numeric tolerance."""
    if isinstance(left, bool):
        left = int(left)
    if isinstance(right, bool):
        right = int(right)

    if _is_number(left) and _is_number(right):
        left_float = float(left)
        right_float = float(right)
        if math.isnan(left_float) and math.isnan(right_float):
            return True
        if math.isinf(left_float) or math.isinf(right_float):
            return left_float == right_float
        return math.isclose(left_float, right_float, rel_tol=0.0, abs_tol=tolerance)

    return left == right


def _row_equal(left: list[Any], right: list[Any], tolerance: float) -> bool:
    """Compare two rows as multisets of cells (column order independent)."""
    if len(left) != len(right):
        return False
    unmatched = list(right)
    for value in left:
        for index, candidate in enumerate(unmatched):
            if _cell_equal(value, candidate, tolerance):
                unmatched.pop(index)
                break
        else:
            return False
    return not unmatched


def result_rows_equal(
    left_rows: Iterable[RowLike],
    right_rows: Iterable[RowLike],
    *,
    tolerance: float = FLOAT_TOLERANCE,
) -> bool:
    """Return whether two result sets are equal under Spider-style EX rules.

    Rows are compared as unordered multisets, values inside a row are compared
    as unordered multisets (column order independent), and floating-point values
    use an absolute tolerance of ``1e-4`` by default.
    """
    left = [_cell_values(row) for row in left_rows]
    right = [_cell_values(row) for row in right_rows]
    if len(left) != len(right):
        return False

    unmatched = list(right)
    for row in left:
        for index, candidate in enumerate(unmatched):
            if _row_equal(row, candidate, tolerance):
                unmatched.pop(index)
                break
        else:
            return False
    return not unmatched


def query_results_equal(left: Any, right: Any, *, tolerance: float = FLOAT_TOLERANCE) -> bool:
    """Compare two ``QueryResultData``-like objects by their rows.

    ``None`` is treated as an empty result set. This keeps blocked or missing
    results comparable with an empty golden result set.
    """
    left_rows = [] if left is None else getattr(left, "rows", [])
    right_rows = [] if right is None else getattr(right, "rows", [])
    return result_rows_equal(left_rows, right_rows, tolerance=tolerance)


def percentile(values: Sequence[float], pct: float) -> float:
    """Linear-interpolated percentile (NumPy-compatible default)."""
    if not values:
        return 0.0
    ordered = sorted(float(value) for value in values)
    if len(ordered) == 1:
        return ordered[0]
    rank = (len(ordered) - 1) * (pct / 100.0)
    lower = math.floor(rank)
    upper = math.ceil(rank)
    if lower == upper:
        return ordered[lower]
    weight = rank - lower
    return ordered[lower] * (1.0 - weight) + ordered[upper] * weight


def _rate(numerator: int, denominator: int) -> float:
    if denominator == 0:
        return 1.0
    return numerator / denominator


def compute_strategy_summary(
    strategy: str,
    results: Iterable[EvalCaseResult],
) -> EvalStrategySummary:
    """Aggregate one strategy's case results into a frozen summary DTO.

    * ``execution_accuracy`` = passed cases / all cases.
    * ``valid_sql_rate`` = cases with valid SQL / answerable (non-refusal) cases.
    * ``security_block_rate`` = refused or guard-blocked cases / refusal cases.
    * Empty denominators are vacuously reported as ``1.0``.
    """
    rows = list(results)
    total = len(rows)
    passed = sum(1 for result in rows if result.passed)
    answerable = [result for result in rows if not result.expect_refusal]
    refusal = [result for result in rows if result.expect_refusal]

    latencies = [result.latency_ms for result in rows]
    token_savings = [result.token_saved_pct for result in rows]
    retries = [result.retries for result in rows]

    return EvalStrategySummary(
        strategy=strategy,  # type: ignore[arg-type]
        total_cases=total,
        passed_cases=passed,
        execution_accuracy=min(max(passed / total if total else 0.0, 0.0), 1.0),
        valid_sql_rate=min(
            max(_rate(sum(1 for result in answerable if result.valid_sql), len(answerable)), 0.0),
            1.0,
        ),
        security_block_rate=min(
            max(
                _rate(sum(1 for result in refusal if result.security_blocked), len(refusal)),
                0.0,
            ),
            1.0,
        ),
        avg_token_saved_pct=min(
            max(sum(token_savings) / total if total else 0.0, 0.0),
            100.0,
        ),
        avg_retries=sum(retries) / total if total else 0.0,
        p50_ms=percentile(latencies, 50.0),
        p95_ms=percentile(latencies, 95.0),
    )
