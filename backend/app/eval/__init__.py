"""Package C — 25-case Spider-style SQL evaluation engine.

Public surface:
    * :data:`app.eval.dataset.EVAL_CASES` — 25 golden cases, 5 per category.
    * :func:`app.eval.metrics.result_rows_equal` — Spider-style execution accuracy.
    * :class:`app.eval.runner.EvalRunner` — dependency-injected 3-strategy matrix.
    * :func:`app.eval.report.render_markdown` / ``render_html`` — reports.
    * ``python -m app.eval.cli`` — offline demo CLI.
"""

from __future__ import annotations

from app.eval.dataset import (
    CATEGORY_CASE_COUNTS,
    EVAL_CASES,
    EvalCaseSpec,
    get_case,
    get_cases,
    get_eval_cases,
    validate_dataset,
)
from app.eval.metrics import (
    FLOAT_TOLERANCE,
    compute_strategy_summary,
    percentile,
    query_results_equal,
    result_rows_equal,
)
from app.eval.report import (
    render_html,
    render_markdown,
    write_html_report,
    write_markdown_report,
    write_reports,
)
from app.eval.runner import (
    EvalRunner,
    EvalRunStore,
    OfflineEvalDatabase,
    OfflineEvalEngine,
    run_offline_eval,
)

__all__ = [
    "CATEGORY_CASE_COUNTS",
    "EVAL_CASES",
    "FLOAT_TOLERANCE",
    "EvalCaseSpec",
    "EvalRunner",
    "EvalRunStore",
    "OfflineEvalDatabase",
    "OfflineEvalEngine",
    "compute_strategy_summary",
    "get_case",
    "get_cases",
    "get_eval_cases",
    "percentile",
    "query_results_equal",
    "render_html",
    "render_markdown",
    "result_rows_equal",
    "run_offline_eval",
    "validate_dataset",
    "write_html_report",
    "write_markdown_report",
    "write_reports",
]
