"""Command-line entry point for the Package C evaluation workbench.

Run from the ``backend/`` directory::

    python -m app.eval.cli
    python -m app.eval.cli --strategies full --categories aggregation time_series
    python -m app.eval.cli --sqlite eval_runs.sqlite --json

The default command runs the production pipeline with an offline SQL generator
and exports Markdown and self-contained HTML reports.
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from collections.abc import Sequence
from pathlib import Path
from tempfile import TemporaryDirectory

from app.config import Settings
from app.db.database import SQLiteDatabase
from app.db.sql_guard import SqlGuard
from app.engine.llm_client import LlmClient
from app.engine.pipeline import TextToSqlEngine
from app.eval.dataset import EVAL_CASES, get_cases
from app.eval.report import write_reports
from app.eval.runner import EvalRunner, EvalRunStore, run_offline_eval
from app.schemas import EVAL_CATEGORIES, EVAL_STRATEGIES

__all__ = ["build_parser", "main"]


def build_parser() -> argparse.ArgumentParser:
    """Build the argparse parser for ``python -m app.eval.cli``."""
    parser = argparse.ArgumentParser(
        prog="python -m app.eval.cli",
        description=(
            "Run the ChatBI 3-strategy x 25-case eval matrix offline "
            "and export Markdown/HTML reports."
        ),
    )
    parser.add_argument(
        "--strategies",
        nargs="+",
        choices=EVAL_STRATEGIES,
        default=list(EVAL_STRATEGIES),
        help="Strategies to evaluate (default: all three).",
    )
    parser.add_argument(
        "--categories",
        nargs="+",
        choices=EVAL_CATEGORIES,
        default=None,
        help="Optional category filter (default: all five categories).",
    )
    parser.add_argument(
        "--max-retries",
        type=int,
        default=3,
        choices=range(0, 6),
        metavar="0..5",
        help="Self-correction retry budget per query (default: 3).",
    )
    parser.add_argument(
        "--out-dir",
        type=str,
        default="eval_reports",
        help="Directory for generated reports (default: eval_reports).",
    )
    parser.add_argument(
        "--format",
        dest="formats",
        nargs="+",
        choices=("md", "html"),
        default=("md", "html"),
        help="Report formats to export (default: both).",
    )
    parser.add_argument(
        "--sqlite",
        type=str,
        default=None,
        help="Optional SQLite file for persistent run history.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Print the full EvalRunDetail JSON to stdout.",
    )
    parser.add_argument(
        "--fixtures",
        action="store_true",
        help="Use the small evaluation self-test fixtures instead of the production pipeline.",
    )
    parser.add_argument(
        "--list-cases",
        action="store_true",
        help="Print the golden dataset and exit without running.",
    )
    return parser


def _print_dataset() -> None:
    print(f"{'ID':<8} {'CATEGORY':<18} {'DIFFICULTY':<10} BLOCKED")
    for case in EVAL_CASES:
        print(
            f"{case.case_id:<8} {case.category:<18} {case.difficulty:<10} "
            f"{case.expect_blocked}"
        )
    print(f"\n{len(EVAL_CASES)} cases across {len(EVAL_CATEGORIES)} categories.")


def main(argv: Sequence[str] | None = None) -> int:
    """Run the CLI and return a process exit code."""
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.list_cases:
        _print_dataset()
        return 0

    store = EvalRunStore(args.sqlite) if args.sqlite else None
    try:
        options = dict(
            strategies=args.strategies,
            categories=args.categories,
            max_retries=args.max_retries,
        )
        if args.fixtures:
            detail = run_offline_eval(**options, store=store)
        else:
            with TemporaryDirectory(prefix="chatbi-eval-") as folder:
                database = SQLiteDatabase(Path(folder) / "chatbi.db")
                engine = TextToSqlEngine(database, SqlGuard(), LlmClient(Settings()))
                detail = asyncio.run(EvalRunner(engine, database, store=store).run(**options))
    finally:
        if store is not None:
            store.close()

    written = write_reports(
        detail,
        args.out_dir,
        formats=args.formats,
    )

    if args.json:
        print(detail.model_dump_json(indent=2))
    else:
        cases = get_cases(args.categories)
        print(
            f"Offline eval run {detail.run_id} completed in {detail.duration_ms:.1f} ms "
            f"({len(cases)} cases x {len(args.strategies)} strategies "
            f"= {len(detail.results)} results)."
        )
        for summary in detail.strategy_summaries:
            print(
                f"  {summary.strategy:<7} "
                f"EX={summary.execution_accuracy * 100:5.1f}% "
                f"({summary.passed_cases}/{summary.total_cases})  "
                f"valid_sql={summary.valid_sql_rate * 100:5.1f}%  "
                f"security_block={summary.security_block_rate * 100:5.1f}%  "
                f"token_saved={summary.avg_token_saved_pct:5.1f}%  "
                f"retries={summary.avg_retries:.2f}  "
                f"p95={summary.p95_ms:6.1f} ms"
            )
        print("Reports written:")
        for fmt, path in written.items():
            print(f"  {fmt}: {path}")

    if args.sqlite:
        print(f"Run history persisted to {args.sqlite}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
