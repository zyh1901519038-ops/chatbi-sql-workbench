"""Markdown and zero-CDN single-file HTML reports for eval runs.

Both renderers are pure functions over :class:`app.schemas.EvalRunDetail`. The
HTML report is fully self-contained: inline CSS, a native inline SVG comparison
chart, and ``<details>`` blocks for bad-case drill-down. It contains no external
scripts, stylesheets, fonts, images, or hyperlinks — no CDN and no network
access is required to open it.
"""

from __future__ import annotations

import html
from collections.abc import Iterable
from pathlib import Path

from app.schemas import (
    EVAL_CATEGORIES,
    EvalCaseResult,
    EvalRunDetail,
    EvalStrategySummary,
)

__all__ = [
    "render_html",
    "render_markdown",
    "write_html_report",
    "write_markdown_report",
    "write_reports",
]

_STRATEGY_COLORS = {
    "naive": "#ef6c6c",
    "pruned": "#4f8ef7",
    "full": "#2fbf8f",
}
_TOKEN_COLOR = "#f0b45c"


def _pct(value: float) -> str:
    return f"{value * 100:.1f}%"


def _pct_100(value: float) -> str:
    return f"{value:.1f}%"


def _ms(value: float) -> str:
    return f"{value:.1f}"


def _by_strategy(
    detail: EvalRunDetail,
    strategy: str,
) -> list[EvalCaseResult]:
    return [result for result in detail.results if result.strategy == strategy]


def _category_rows(
    detail: EvalRunDetail,
) -> list[tuple[str, str, int, int]]:
    """Return (category, strategy, total, passed) rows for present categories."""
    categories = [
        category
        for category in EVAL_CATEGORIES
        if any(result.category == category for result in detail.results)
    ]
    rows: list[tuple[str, str, int, int]] = []
    for category in categories:
        for strategy in detail.strategies:
            results = [
                result
                for result in detail.results
                if result.category == category and result.strategy == strategy
            ]
            if results:
                rows.append(
                    (
                        category,
                        strategy,
                        len(results),
                        sum(1 for result in results if result.passed),
                    )
                )
    return rows


def _bad_cases(detail: EvalRunDetail) -> list[EvalCaseResult]:
    return [result for result in detail.results if not result.passed]


def _security_cases(detail: EvalRunDetail) -> list[EvalCaseResult]:
    return [result for result in detail.results if result.expect_refusal]


def _summary_header() -> str:
    return (
        "| Strategy | Passed | Execution Accuracy | Valid SQL | Security Block | "
        "Token Saved | Avg Retries | P50 (ms) | P95 (ms) |\n"
        "|---|---|---|---|---|---|---|---|---|"
    )


def _summary_row(summary: EvalStrategySummary) -> str:
    return (
        f"| {summary.strategy} | {summary.passed_cases}/{summary.total_cases} | "
        f"{_pct(summary.execution_accuracy)} | {_pct(summary.valid_sql_rate)} | "
        f"{_pct(summary.security_block_rate)} | "
        f"{_pct_100(summary.avg_token_saved_pct)} | "
        f"{summary.avg_retries:.2f} | {_ms(summary.p50_ms)} | {_ms(summary.p95_ms)} |"
    )


def render_markdown(detail: EvalRunDetail) -> str:
    """Render a human-readable Markdown comparison report."""
    lines: list[str] = [
        "# ChatBI SQL Workbench — Eval Report",
        "",
        f"- **Run ID**: `{detail.run_id}`",
        f"- **Created**: {detail.created_at}",
        f"- **Status**: {detail.status}",
        f"- **Cases**: {detail.total_cases}",
        f"- **Strategies**: {', '.join(detail.strategies)}",
        f"- **Duration**: {_ms(detail.duration_ms)} ms",
        f"- **Total case results**: {len(detail.results)}",
        "",
        "Execution accuracy compares generated and golden result sets as unordered "
        "multisets with order-insensitive columns and an absolute numeric tolerance "
        "of `1e-4` (Spider style).",
        "",
        "## Strategy Comparison",
        "",
        _summary_header(),
        *[_summary_row(summary) for summary in detail.strategy_summaries],
        "",
    ]

    category_rows = _category_rows(detail)
    if category_rows:
        lines.extend(
            [
                "## Category Breakdown",
                "",
                "| Category | Strategy | Passed | Accuracy |",
                "|---|---|---|---|",
            ]
        )
        for category, strategy, total, passed in category_rows:
            accuracy = passed / total if total else 0.0
            lines.append(f"| {category} | {strategy} | {passed}/{total} | {_pct(accuracy)} |")
        lines.append("")

    security = _security_cases(detail)
    if security:
        blocked = sum(1 for result in security if result.security_blocked)
        lines.extend(
            [
                "## Security Refusal Coverage",
                "",
                f"- Refusal cases evaluated: {len(security)}",
                f"- Correctly refused or guard-blocked: {blocked}/{len(security)}",
                "",
            ]
        )

    bad = _bad_cases(detail)
    lines.extend(["## Bad Cases", ""])
    if not bad:
        lines.extend(["No failing cases in this run.", ""])
    else:
        lines.append(f"{len(bad)} failing case result(s), grouped by strategy.")
        lines.append("")
        for index, result in enumerate(bad, start=1):
            lines.extend(
                [
                    f"### {index}. `{result.case_id}` — {result.strategy} "
                    f"({result.category})",
                    "",
                    f"- **Question**: {result.question}",
                    f"- **Failure**: {result.failure_reason or 'unknown failure'}",
                    f"- **Valid SQL**: {result.valid_sql}",
                    f"- **Security blocked**: {result.security_blocked}",
                    f"- **Retries**: {result.retries}",
                    f"- **Latency**: {_ms(result.latency_ms)} ms",
                    "",
                    "Generated SQL:",
                    "",
                    "```sql",
                    result.generated_sql or "-- no SQL generated --",
                    "```",
                    "",
                ]
            )

    lines.extend(
        [
            "---",
            "",
            "Generated by Package C `app.eval.report`.",
            "",
        ]
    )
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# HTML report
# ---------------------------------------------------------------------------


def _svg_compare_chart(detail: EvalRunDetail) -> str:
    """Build a native SVG grouped bar chart (EX + token savings per strategy)."""
    width = 780
    row_height = 64
    top = 34
    left = 120
    plot_width = 560
    height = top + row_height * max(len(detail.strategy_summaries), 1) + 30
    parts = [
        f'<svg viewBox="0 0 {width} {height}" role="img" '
        'aria-label="Execution accuracy and token savings by strategy" '
        'class="chart">',
        "<title>Execution accuracy and token savings by strategy</title>",
    ]
    # Grid lines and axis labels at 0/25/50/75/100%.
    for tick in (0, 25, 50, 75, 100):
        x = left + plot_width * tick / 100.0
        parts.append(
            f'<line x1="{x:.1f}" y1="{top - 8}" x2="{x:.1f}" '
            f'y2="{height - 22}" class="grid"/>'
        )
        parts.append(
            f'<text x="{x:.1f}" y="{height - 6}" class="axis" text-anchor="middle">'
            f"{tick}%</text>"
        )

    for position, summary in enumerate(detail.strategy_summaries):
        y = top + position * row_height
        ex_width = plot_width * summary.execution_accuracy
        token_width = plot_width * summary.avg_token_saved_pct / 100.0
        parts.append(
            f'<text x="{left - 12}" y="{y + 18}" class="strategy" '
            f'text-anchor="end">{html.escape(summary.strategy)}</text>'
        )
        parts.append(
            f'<rect x="{left}" y="{y + 4}" width="{ex_width:.1f}" height="18" '
            f'rx="3" fill="#4f8ef7"><title>EX {_pct(summary.execution_accuracy)}</title>'
            "</rect>"
        )
        parts.append(
            f'<text x="{left + ex_width + 6:.1f}" y="{y + 18}" class="value">'
            f"EX {_pct(summary.execution_accuracy)}</text>"
        )
        parts.append(
            f'<rect x="{left}" y="{y + 28}" width="{token_width:.1f}" height="18" '
            f'rx="3" fill="{_TOKEN_COLOR}">'
            f"<title>Token saved {_pct_100(summary.avg_token_saved_pct)}</title>"
            "</rect>"
        )
        parts.append(
            f'<text x="{left + token_width + 6:.1f}" y="{y + 42}" class="value">'
            f"Token saved {_pct_100(summary.avg_token_saved_pct)}</text>"
        )
    parts.append("</svg>")
    return "".join(parts)


def _html_summary_rows(detail: EvalRunDetail) -> str:
    rows: list[str] = []
    for summary in detail.strategy_summaries:
        color = _STRATEGY_COLORS.get(summary.strategy, "#6b7280")
        rows.append(
            "<tr>"
            f'<td><span class="dot" style="background:{color}"></span>'
            f"{html.escape(summary.strategy)}</td>"
            f"<td>{summary.passed_cases}/{summary.total_cases}</td>"
            f"<td>{_pct(summary.execution_accuracy)}</td>"
            f"<td>{_pct(summary.valid_sql_rate)}</td>"
            f"<td>{_pct(summary.security_block_rate)}</td>"
            f"<td>{_pct_100(summary.avg_token_saved_pct)}</td>"
            f"<td>{summary.avg_retries:.2f}</td>"
            f"<td>{_ms(summary.p50_ms)}</td>"
            f"<td>{_ms(summary.p95_ms)}</td>"
            "</tr>"
        )
    return "".join(rows)


def _html_category_rows(detail: EvalRunDetail) -> str:
    rows: list[str] = []
    for category, strategy, total, passed in _category_rows(detail):
        accuracy = passed / total if total else 0.0
        rows.append(
            "<tr>"
            f"<td>{html.escape(category)}</td>"
            f"<td>{html.escape(strategy)}</td>"
            f"<td>{passed}/{total}</td>"
            f"<td>{_pct(accuracy)}</td>"
            "</tr>"
        )
    return "".join(rows)


def _html_bad_cases(detail: EvalRunDetail) -> str:
    bad = _bad_cases(detail)
    if not bad:
        return '<p class="empty">No failing cases in this run.</p>'
    blocks: list[str] = []
    for result in bad:
        sql = html.escape(result.generated_sql or "-- no SQL generated --")
        blocks.append(
            "<details class=\"badcase\">"
            f"<summary><code>{html.escape(result.case_id)}</code> "
            f"<span class=\"pill\">{html.escape(result.strategy)}</span> "
            f"<span class=\"muted\">{html.escape(result.category)}</span></summary>"
            f"<p><strong>Question:</strong> {html.escape(result.question)}</p>"
            f"<p><strong>Failure:</strong> "
            f"{html.escape(result.failure_reason or 'unknown failure')}</p>"
            "<p class=\"muted\">"
            f"valid_sql={result.valid_sql} &middot; "
            f"security_blocked={result.security_blocked} &middot; "
            f"retries={result.retries} &middot; latency={_ms(result.latency_ms)} ms"
            "</p>"
            f"<pre><code>{sql}</code></pre>"
            "</details>"
        )
    return (
        f'<p class="muted">{len(bad)} failing case result(s).</p>' + "".join(blocks)
    )


def _html_security_note(detail: EvalRunDetail) -> str:
    security = _security_cases(detail)
    if not security:
        return ""
    blocked = sum(1 for result in security if result.security_blocked)
    return (
        '<p class="note">Security refusal coverage: '
        f"<strong>{blocked}/{len(security)}</strong> refusal cases correctly "
        "blocked or refused.</p>"
    )


_HTML_STYLE = """
:root {
  color-scheme: light;
  --bg: #f5f7fb;
  --card: #ffffff;
  --ink: #172033;
  --muted: #667085;
  --line: #e3e8f0;
  --accent: #2f5bea;
}
* { box-sizing: border-box; }
body {
  margin: 0;
  padding: 32px 20px 56px;
  background: var(--bg);
  color: var(--ink);
  font-family: "Segoe UI", system-ui, -apple-system, sans-serif;
  line-height: 1.55;
}
main { max-width: 1080px; margin: 0 auto; }
h1 { font-size: 28px; margin: 0 0 4px; letter-spacing: -0.02em; }
h2 { font-size: 19px; margin: 32px 0 12px; }
.sub { color: var(--muted); margin: 0 0 20px; }
.card {
  background: var(--card);
  border: 1px solid var(--line);
  border-radius: 14px;
  padding: 20px 22px;
  box-shadow: 0 10px 30px rgba(23, 32, 51, 0.05);
}
.meta { display: flex; flex-wrap: wrap; gap: 8px 28px; color: var(--muted); font-size: 14px; }
.meta strong { color: var(--ink); font-weight: 600; }
.chart { width: 100%; height: auto; display: block; }
.chart .grid { stroke: var(--line); stroke-width: 1; }
.chart .axis { fill: var(--muted); font-size: 11px; }
.chart .strategy { fill: var(--ink); font-size: 14px; font-weight: 600; }
.chart .value { fill: var(--muted); font-size: 12px; }
.legend { display: flex; gap: 18px; color: var(--muted); font-size: 13px; margin-top: 6px; }
.legend span { display: inline-flex; align-items: center; gap: 6px; }
.swatch { width: 12px; height: 12px; border-radius: 3px; display: inline-block; }
table { width: 100%; border-collapse: collapse; font-size: 14px; }
th, td { text-align: left; padding: 10px 12px; border-bottom: 1px solid var(--line); }
th {
  color: var(--muted);
  font-weight: 600;
  font-size: 12px;
  text-transform: uppercase;
  letter-spacing: 0.04em;
}
tbody tr:last-child td { border-bottom: 0; }
.dot { width: 9px; height: 9px; border-radius: 50%; display: inline-block; margin-right: 7px; }
.pill {
  display: inline-block;
  padding: 1px 8px;
  border-radius: 999px;
  background: #eef2ff;
  color: var(--accent);
  font-size: 12px;
  font-weight: 600;
}
.muted { color: var(--muted); }
.note { color: var(--muted); margin: 10px 0 0; }
.badcase {
  border: 1px solid var(--line);
  border-radius: 10px;
  padding: 12px 16px;
  margin: 10px 0;
  background: #fbfcff;
}
.badcase summary { cursor: pointer; font-weight: 600; }
.badcase pre {
  overflow-x: auto;
  background: #111827;
  color: #e5e7eb;
  padding: 14px;
  border-radius: 8px;
  font-size: 13px;
  line-height: 1.5;
}
.badcase code { font-family: "Cascadia Code", Consolas, monospace; }
.empty { color: var(--muted); }
footer { margin-top: 28px; color: var(--muted); font-size: 12px; text-align: center; }
@media (max-width: 680px) {
  body { padding: 18px 12px 40px; }
  .card { padding: 16px; }
  th, td { padding: 8px; }
}
""".strip()


def render_html(detail: EvalRunDetail) -> str:
    """Render a fully self-contained single-file HTML report."""
    chart = _svg_compare_chart(detail)
    security_note = _html_security_note(detail)
    bad_cases = _html_bad_cases(detail)
    category_rows = _html_category_rows(detail)
    category_section = ""
    if category_rows:
        category_section = (
            "<h2>Category Breakdown</h2>"
            '<div class="card"><table><thead><tr>'
            "<th>Category</th><th>Strategy</th><th>Passed</th><th>Accuracy</th>"
            "</tr></thead><tbody>"
            f"{category_rows}</tbody></table></div>"
        )

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>ChatBI Eval Report — {html.escape(detail.run_id)}</title>
<style>
{_HTML_STYLE}
</style>
</head>
<body>
<main>
  <h1>ChatBI SQL Workbench — Eval Report</h1>
  <p class="sub">Spider-style execution-accuracy comparison across SQL strategies.</p>

  <section class="card">
    <div class="meta">
      <div><strong>Run</strong> {html.escape(detail.run_id)}</div>
      <div><strong>Created</strong> {html.escape(detail.created_at)}</div>
      <div><strong>Status</strong> {html.escape(detail.status)}</div>
      <div><strong>Cases</strong> {detail.total_cases}</div>
      <div><strong>Strategies</strong> {html.escape(", ".join(detail.strategies))}</div>
      <div><strong>Results</strong> {len(detail.results)}</div>
      <div><strong>Duration</strong> {_ms(detail.duration_ms)} ms</div>
    </div>
  </section>

  <h2>Strategy Comparison</h2>
  <section class="card">
    {chart}
    <div class="legend">
      <span><i class="swatch" style="background:#4f8ef7"></i>Execution accuracy</span>
      <span><i class="swatch" style="background:{_TOKEN_COLOR}"></i>Average token saved</span>
    </div>
    {security_note}
    <table>
      <thead><tr>
        <th>Strategy</th><th>Passed</th><th>Execution Accuracy</th><th>Valid SQL</th>
        <th>Security Block</th><th>Token Saved</th><th>Avg Retries</th>
        <th>P50 (ms)</th><th>P95 (ms)</th>
      </tr></thead>
      <tbody>{_html_summary_rows(detail)}</tbody>
    </table>
  </section>

  {category_section}

  <h2>Bad Cases</h2>
  <section class="card">
    {bad_cases}
  </section>

  <footer>Generated by Package C app.eval.report · self-contained, no external assets.</footer>
</main>
</body>
</html>
"""


# ---------------------------------------------------------------------------
# File helpers
# ---------------------------------------------------------------------------


def write_markdown_report(
    detail: EvalRunDetail,
    path: str | Path,
) -> Path:
    """Write the Markdown report to an explicit path."""
    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(render_markdown(detail), encoding="utf-8")
    return destination


def write_html_report(
    detail: EvalRunDetail,
    path: str | Path,
) -> Path:
    """Write the self-contained HTML report to an explicit path."""
    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(render_html(detail), encoding="utf-8")
    return destination


def write_reports(
    detail: EvalRunDetail,
    out_dir: str | Path,
    *,
    formats: Iterable[str] = ("md", "html"),
    stem: str = "eval_report",
) -> dict[str, Path]:
    """Write the requested report formats and return their paths."""
    requested = tuple(dict.fromkeys(formats))
    unknown = [fmt for fmt in requested if fmt not in ("md", "html")]
    if unknown:
        raise ValueError(f"unknown report formats: {unknown}")
    if not requested:
        raise ValueError("at least one report format is required")
    directory = Path(out_dir)
    directory.mkdir(parents=True, exist_ok=True)
    written: dict[str, Path] = {}
    if "md" in requested:
        written["md"] = write_markdown_report(detail, directory / f"{stem}.md")
    if "html" in requested:
        written["html"] = write_html_report(detail, directory / f"{stem}.html")
    return written
