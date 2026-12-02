import { Fragment, useEffect, useMemo, useState } from "react";
import {
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Download,
  FileCode2,
  FileText,
  Loader2,
  Play,
  ShieldCheck,
  XCircle,
} from "lucide-react";
import type {
  EvalCase,
  EvalCaseResult,
  EvalCategory,
  EvalRunDetail,
  EvalRunSummary,
  EvalStrategy,
} from "../types/api";
import { EVAL_CATEGORIES, EVAL_STRATEGIES } from "../types/api";
import {
  ApiError,
  fetchEvalCases,
  fetchEvalRunDetail,
  fetchEvalRuns,
  startEvalRun,
} from "../api/client";
import { EvalGroupedBarChart } from "../components/EvalGroupedBarChart";
import { SqlCodeBlock } from "../components/SqlCodeBlock";
import { triggerDownload } from "../components/DataTable";

interface EvalDashboardPageProps {
  byokPayload: {
    byok_api_key: string | null;
    byok_base_url: string | null;
    byok_model: string | null;
  };
}

const CATEGORY_LABELS: Record<EvalCategory, string> = {
  aggregation: "聚合统计 (Aggregation)",
  multi_join: "多表关联 (Multi-Join)",
  time_series: "时间序列 (Time Series)",
  window_funnel: "窗口漏斗 (Window/Funnel)",
  security_refusal: "安全拒答 (Security Refusal)",
};

function fmtPct(v: number): string {
  const pct = v <= 1 ? v * 100 : v;
  return `${pct.toFixed(1)}%`;
}

function escapeHtml(str: string): string {
  return str
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function generateMarkdownReport(detail: EvalRunDetail, casesById: Map<string, EvalCase>): string {
  const lines: string[] = [
    `# ChatBI SQL Workbench — Eval Benchmark Report`,
    ``,
    `- **Run ID**: \`${detail.run_id}\``,
    `- **Created At**: ${detail.created_at}`,
    `- **Total Cases**: ${detail.total_cases}`,
    `- **Duration**: ${detail.duration_ms.toFixed(0)} ms`,
    ``,
    `## Strategy Summary`,
    ``,
    `| Strategy | Passed / Total | EX Accuracy | Valid SQL Rate | Security Block Rate | Avg Token Saved | Avg Retries | P50 (ms) | P95 (ms) |`,
    `|---|---:|---:|---:|---:|---:|---:|---:|---:|`,
    ...detail.strategy_summaries.map(
      (s) =>
        `| ${s.strategy} | ${s.passed_cases}/${s.total_cases} | ${fmtPct(s.execution_accuracy)} | ${fmtPct(s.valid_sql_rate)} | ${fmtPct(s.security_block_rate)} | ${s.avg_token_saved_pct.toFixed(1)}% | ${s.avg_retries.toFixed(2)} | ${s.p50_ms.toFixed(0)} | ${s.p95_ms.toFixed(0)} |`,
    ),
    ``,
    `## Case-by-Case Breakdown`,
    ``,
  ];

  for (const r of detail.results) {
    const refCase = casesById.get(r.case_id);
    lines.push(
      `### [${r.passed ? "PASS" : "FAIL"}] ${r.case_id} (${r.strategy} · ${r.category})`,
      `- **Question**: ${r.question}`,
      `- **Retries**: ${r.retries} · **Latency**: ${r.latency_ms.toFixed(0)} ms · **Token Saved**: ${r.token_saved_pct.toFixed(1)}%`,
    );
    if (r.failure_reason) lines.push(`- **Failure Reason**: ${r.failure_reason}`);
    if (r.generated_sql) {
      lines.push(`- **Generated SQL**:\n\`\`\`sql\n${r.generated_sql}\n\`\`\``);
    }
    if (refCase?.reference_sql) {
      lines.push(`- **Gold SQL**:\n\`\`\`sql\n${refCase.reference_sql}\n\`\`\``);
    }
    lines.push("");
  }

  return lines.join("\n");
}

function generateHtmlReport(detail: EvalRunDetail, casesById: Map<string, EvalCase>): string {
  const summaryRows = detail.strategy_summaries
    .map(
      (s) => `<tr>
        <td><strong>${escapeHtml(s.strategy)}</strong></td>
        <td>${s.passed_cases}/${s.total_cases}</td>
        <td>${fmtPct(s.execution_accuracy)}</td>
        <td>${fmtPct(s.valid_sql_rate)}</td>
        <td>${fmtPct(s.security_block_rate)}</td>
        <td>${s.avg_token_saved_pct.toFixed(1)}%</td>
        <td>${s.p50_ms.toFixed(0)} ms / ${s.p95_ms.toFixed(0)} ms</td>
      </tr>`,
    )
    .join("");

  const caseRows = detail.results
    .map((r) => {
      const gold = casesById.get(r.case_id)?.reference_sql ?? "N/A (Security Refusal)";
      return `<tr>
        <td><code>${escapeHtml(r.case_id)}</code></td>
        <td>${escapeHtml(r.strategy)}</td>
        <td>${escapeHtml(r.category)}</td>
        <td style="color:${r.passed ? "#059669" : "#e11d48"};font-weight:600">${r.passed ? "PASS" : "FAIL"}</td>
        <td>${escapeHtml(r.question)}</td>
        <td><pre>${escapeHtml(r.generated_sql ?? "—")}</pre></td>
        <td><pre>${escapeHtml(gold)}</pre></td>
      </tr>`;
    })
    .join("");

  return `<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8" />
<title>ChatBI Eval Report - ${escapeHtml(detail.run_id)}</title>
<style>
  body { font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; margin: 32px; background: #0f172a; color: #f1f5f9; }
  h1, h2 { color: #fff; }
  table { width: 100%; border-collapse: collapse; margin: 16px 0 32px; font-size: 13px; }
  th, td { border: 1px solid #334155; padding: 8px 10px; text-align: left; vertical-align: top; }
  th { background: #1e293b; }
  pre { margin: 0; white-space: pre-wrap; font-family: ui-monospace, monospace; font-size: 11px; color: #cbd5e1; }
</style>
</head>
<body>
  <h1>ChatBI SQL Workbench — Eval Report</h1>
  <p>Run ID: <code>${escapeHtml(detail.run_id)}</code> · Created: ${escapeHtml(detail.created_at)} · Duration: ${detail.duration_ms.toFixed(0)} ms</p>
  <h2>Strategy Comparison</h2>
  <table>
    <thead><tr><th>Strategy</th><th>Passed</th><th>EX Accuracy</th><th>Valid SQL</th><th>Security Block</th><th>Token Saved</th><th>P50 / P95</th></tr></thead>
    <tbody>${summaryRows}</tbody>
  </table>
  <h2>Case-by-Case Details</h2>
  <table>
    <thead><tr><th>Case</th><th>Strategy</th><th>Category</th><th>Status</th><th>Question</th><th>Generated SQL</th><th>Gold SQL</th></tr></thead>
    <tbody>${caseRows}</tbody>
  </table>
</body>
</html>`;
}

export function EvalDashboardPage({ byokPayload }: EvalDashboardPageProps) {
  const [runs, setRuns] = useState<EvalRunSummary[]>([]);
  const [cases, setCases] = useState<EvalCase[]>([]);
  const [activeRun, setActiveRun] = useState<EvalRunDetail | null>(null);
  const [selectedStrategies, setSelectedStrategies] = useState<EvalStrategy[]>([
    "naive",
    "pruned",
    "full",
  ]);
  const [loadingInit, setLoadingInit] = useState(true);
  const [runningEval, setRunningEval] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  // Filters
  const [categoryFilter, setCategoryFilter] = useState<EvalCategory | "all">("all");
  const [strategyFilter, setStrategyFilter] = useState<EvalStrategy | "all">("all");
  const [badCasesOnly, setBadCasesOnly] = useState(false);
  const [expandedRowKey, setExpandedRowKey] = useState<string | null>(null);

  const casesById = useMemo(() => {
    const map = new Map<string, EvalCase>();
    for (const c of cases) map.set(c.case_id, c);
    return map;
  }, [cases]);

  useEffect(() => {
    let cancelled = false;
    const init = async () => {
      setLoadingInit(true);
      setErrorMsg(null);
      try {
        const [casesRes, runsRes] = await Promise.all([
          fetchEvalCases().catch(() => [] as EvalCase[]),
          fetchEvalRuns().catch(() => [] as EvalRunSummary[]),
        ]);
        if (cancelled) return;
        setCases(casesRes);
        setRuns(runsRes);
        if (runsRes.length > 0) {
          const detail = await fetchEvalRunDetail(runsRes[0].run_id);
          if (!cancelled) setActiveRun(detail);
        }
      } catch (err) {
        if (!cancelled) {
          setErrorMsg(err instanceof Error ? err.message : "加载评测数据失败");
        }
      } finally {
        if (!cancelled) setLoadingInit(false);
      }
    };
    void init();
    return () => {
      cancelled = true;
    };
  }, []);

  const toggleStrategy = (s: EvalStrategy) => {
    setSelectedStrategies((prev) => {
      if (prev.includes(s)) {
        if (prev.length === 1) return prev; // keep at least one
        return prev.filter((item) => item !== s);
      }
      return [...prev, s];
    });
  };

  const handleRunEval = async () => {
    setRunningEval(true);
    setErrorMsg(null);
    try {
      const detail = await startEvalRun({
        strategies: selectedStrategies,
        categories: null,
        max_retries: 3,
        ...byokPayload,
      });
      setActiveRun(detail);
      setRuns((prev) => [detail, ...prev.filter((r) => r.run_id !== detail.run_id)]);
    } catch (err) {
      setErrorMsg(
        err instanceof ApiError
          ? err.detail
          : err instanceof Error
            ? err.message
            : "触发评测运行失败",
      );
    } finally {
      setRunningEval(false);
    }
  };

  const handleSelectHistoricalRun = async (runId: string) => {
    setErrorMsg(null);
    try {
      const detail = await fetchEvalRunDetail(runId);
      setActiveRun(detail);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "加载历史评测详情失败");
    }
  };

  const filteredResults: EvalCaseResult[] = useMemo(() => {
    if (!activeRun) return [];
    return activeRun.results.filter((r) => {
      if (categoryFilter !== "all" && r.category !== categoryFilter) return false;
      if (strategyFilter !== "all" && r.strategy !== strategyFilter) return false;
      if (badCasesOnly && r.passed) return false;
      return true;
    });
  }, [activeRun, categoryFilter, strategyFilter, badCasesOnly]);

  const handleDownloadMarkdown = () => {
    if (!activeRun) return;
    const md = generateMarkdownReport(activeRun, casesById);
    triggerDownload(md, `chatbi-eval-${activeRun.run_id}.md`, "text/markdown;charset=utf-8;");
  };

  const handleDownloadHtml = () => {
    if (!activeRun) return;
    const html = generateHtmlReport(activeRun, casesById);
    triggerDownload(html, `chatbi-eval-${activeRun.run_id}.html`, "text/html;charset=utf-8;");
  };

  return (
    <div data-testid="eval-dashboard-page" className="space-y-5">
      {/* Control Header */}
      <section className="wb-card p-4 sm:p-5">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div>
            <h1 className="text-base font-bold tracking-tight text-[var(--text-primary)] sm:text-lg">
              Eval 25-Case 多策略评测对比看板
            </h1>
            <p className="text-xs text-[var(--text-muted)]">
              覆盖 5 大核心题型 · 量化对比 Naive / Schema Pruned / Full (AST Guard + Self-Correction) 的准确率、安全拦截与 Token 成本
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            {runs.length > 0 && (
              <select
                aria-label="选择历史评测记录"
                value={activeRun?.run_id ?? ""}
                onChange={(e) => void handleSelectHistoricalRun(e.target.value)}
                className="wb-input rounded-lg px-2.5 py-2 font-mono text-xs"
              >
                {runs.map((r) => (
                  <option key={r.run_id} value={r.run_id}>
                    {r.run_id} ({r.total_cases} cases)
                  </option>
                ))}
              </select>
            )}

            <button
              type="button"
              data-testid="eval-run-btn"
              disabled={runningEval}
              onClick={() => void handleRunEval()}
              className="inline-flex items-center gap-1.5 rounded-xl bg-[var(--accent)] px-4 py-2 text-xs font-semibold text-white shadow-sm transition-colors hover:bg-[var(--accent-hover)] disabled:opacity-60 sm:text-sm"
            >
              {runningEval ? (
                <Loader2 className="h-4 w-4 animate-spin" />
              ) : (
                <Play className="h-4 w-4 fill-current" />
              )}
              {runningEval ? "评测运行中..." : "一键运行评测"}
            </button>

            {activeRun && (
              <>
                <button
                  type="button"
                  data-testid="eval-export-md"
                  onClick={handleDownloadMarkdown}
                  className="inline-flex items-center gap-1 rounded-lg border border-[var(--border-strong)] bg-[var(--bg-surface-elevated)] px-3 py-2 text-xs font-medium text-[var(--text-secondary)] hover:border-[var(--accent)] hover:text-[var(--text-primary)]"
                >
                  <FileText className="h-3.5 w-3.5" />
                  Markdown
                </button>
                <button
                  type="button"
                  data-testid="eval-export-html"
                  onClick={handleDownloadHtml}
                  className="inline-flex items-center gap-1 rounded-lg border border-[var(--border-strong)] bg-[var(--bg-surface-elevated)] px-3 py-2 text-xs font-medium text-[var(--text-secondary)] hover:border-[var(--accent)] hover:text-[var(--text-primary)]"
                >
                  <FileCode2 className="h-3.5 w-3.5" />
                  HTML 报告
                </button>
              </>
            )}
          </div>
        </div>

        {/* Strategy Selection Checkboxes */}
        <div className="mt-3.5 flex flex-wrap items-center gap-3 text-xs">
          <span className="font-medium text-[var(--text-muted)]">参评策略：</span>
          {EVAL_STRATEGIES.map((strat) => (
            <label
              key={strat}
              className="inline-flex cursor-pointer items-center gap-1.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-elevated)] px-2.5 py-1 text-[var(--text-secondary)]"
            >
              <input
                type="checkbox"
                checked={selectedStrategies.includes(strat)}
                onChange={() => toggleStrategy(strat)}
                className="accent-[var(--accent)]"
              />
              <span className="font-mono font-medium">{strat}</span>
            </label>
          ))}
        </div>
      </section>

      {errorMsg && (
        <div className="rounded-xl border border-rose-500/40 bg-[var(--danger-soft)] p-4 text-xs text-[var(--danger)]">
          {errorMsg}
        </div>
      )}

      {loadingInit && (
        <div className="wb-card flex items-center justify-center gap-2 py-16 text-xs text-[var(--text-muted)]">
          <Loader2 className="h-4 w-4 animate-spin" />
          正在加载历史评测数据与基准题集...
        </div>
      )}

      {!loadingInit && !activeRun && (
        <div className="wb-card flex flex-col items-center justify-center px-6 py-16 text-center">
          <Download className="h-8 w-8 text-[var(--accent)]" />
          <h2 className="mt-3 text-sm font-semibold text-[var(--text-primary)]">
            暂无历史评测记录
          </h2>
          <p className="mt-1 text-xs text-[var(--text-muted)]">
            点击右上角「一键运行评测」，立即在 25 道基准题上对比 Naive / Pruned / Full 三大策略。
          </p>
        </div>
      )}

      {activeRun && (
        <>
          {/* Strategy KPI Cards */}
          <div className="grid grid-cols-1 gap-3 md:grid-cols-3">
            {activeRun.strategy_summaries.map((s) => (
              <div key={s.strategy} className="wb-card p-4">
                <div className="flex items-center justify-between">
                  <span className="font-mono text-xs font-bold uppercase tracking-wider text-[var(--accent)]">
                    {s.strategy}
                  </span>
                  <span className="font-mono text-xs tabular-nums text-[var(--text-muted)]">
                    {s.passed_cases} / {s.total_cases} Passed
                  </span>
                </div>
                <div className="mt-3 grid grid-cols-2 gap-3">
                  <div>
                    <p className="text-[11px] text-[var(--text-muted)]">Execution Accuracy</p>
                    <p className="text-2xl font-bold tabular-nums text-[var(--text-primary)]">
                      {fmtPct(s.execution_accuracy)}
                    </p>
                  </div>
                  <div>
                    <p className="text-[11px] text-[var(--text-muted)]">Token 节省率</p>
                    <p className="text-2xl font-bold tabular-nums text-[var(--success)]">
                      {s.avg_token_saved_pct.toFixed(1)}%
                    </p>
                  </div>
                </div>
                <div className="mt-3 flex flex-wrap items-center justify-between gap-2 border-t border-[var(--border-subtle)] pt-2.5 text-[11px] tabular-nums text-[var(--text-muted)]">
                  <span>Valid SQL: {fmtPct(s.valid_sql_rate)}</span>
                  <span>Sec Block: {fmtPct(s.security_block_rate)}</span>
                  <span>P95: {s.p95_ms.toFixed(0)}ms</span>
                </div>
              </div>
            ))}
          </div>

          {/* Native SVG Grouped Bar Chart + Latency Comparison */}
          <EvalGroupedBarChart summaries={activeRun.strategy_summaries} />

          {/* Case-by-case Table with 5-Category Filter + Expandable Gold SQL Diff */}
          <section className="wb-card p-4 sm:p-5">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div>
                <h2 className="text-sm font-semibold text-[var(--text-primary)]">
                  逐题评测明细 & Bad-case 诊断（{filteredResults.length} 条）
                </h2>
                <p className="text-xs text-[var(--text-muted)]">
                  点击任意行展开对比 Generated SQL vs Gold Reference SQL
                </p>
              </div>

              <div className="flex flex-wrap items-center gap-2 text-xs">
                <select
                  aria-label="按策略筛选"
                  value={strategyFilter}
                  onChange={(e) => setStrategyFilter(e.target.value as EvalStrategy | "all")}
                  className="wb-input rounded-lg px-2.5 py-1.5 text-xs"
                >
                  <option value="all">全部策略</option>
                  {EVAL_STRATEGIES.map((s) => (
                    <option key={s} value={s}>
                      {s}
                    </option>
                  ))}
                </select>

                <label className="inline-flex cursor-pointer items-center gap-1.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-elevated)] px-2.5 py-1.5 text-[var(--text-secondary)]">
                  <input
                    type="checkbox"
                    checked={badCasesOnly}
                    onChange={(e) => setBadCasesOnly(e.target.checked)}
                    className="accent-[var(--danger)]"
                  />
                  仅看 Bad-case
                </label>
              </div>
            </div>

            {/* 5 Category Filter Pills */}
            <div className="mt-3 flex flex-wrap gap-1.5">
              <button
                type="button"
                data-testid="eval-cat-all"
                onClick={() => setCategoryFilter("all")}
                className={`rounded-full px-3 py-1 text-xs font-medium transition-colors ${
                  categoryFilter === "all"
                    ? "bg-[var(--accent)] text-white"
                    : "bg-[var(--bg-subtle)] text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
                }`}
              >
                全部题型
              </button>
              {EVAL_CATEGORIES.map((cat) => (
                <button
                  key={cat}
                  type="button"
                  data-testid={`eval-cat-${cat}`}
                  onClick={() => setCategoryFilter(cat)}
                  className={`rounded-full px-3 py-1 text-xs font-medium transition-colors ${
                    categoryFilter === cat
                      ? "bg-[var(--accent)] text-white"
                      : "bg-[var(--bg-subtle)] text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
                  }`}
                >
                  {CATEGORY_LABELS[cat]}
                </button>
              ))}
            </div>

            {/* Results Table */}
            <div className="mt-4 overflow-x-auto rounded-xl border border-[var(--border-subtle)]">
              <table className="w-full border-collapse text-left text-xs">
                <thead className="bg-[var(--bg-surface-elevated)] text-[11px] text-[var(--text-muted)]">
                  <tr>
                    <th className="w-8 px-3 py-2.5" />
                    <th className="px-3 py-2.5">Case ID</th>
                    <th className="px-3 py-2.5">策略</th>
                    <th className="px-3 py-2.5">题型</th>
                    <th className="px-3 py-2.5">问题</th>
                    <th className="px-3 py-2.5">结果</th>
                    <th className="px-3 py-2.5">重试</th>
                    <th className="px-3 py-2.5">耗时</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[var(--border-subtle)]">
                  {filteredResults.map((row) => {
                    const key = `${row.case_id}-${row.strategy}`;
                    const expanded = expandedRowKey === key;
                    const goldCase = casesById.get(row.case_id);

                    return (
                      <Fragment key={key}>
                        <tr
                          data-testid={`eval-row-${key}`}
                          onClick={() => setExpandedRowKey(expanded ? null : key)}
                          className="cursor-pointer transition-colors hover:bg-[var(--bg-subtle)]/50"
                        >
                          <td className="px-3 py-2.5 text-[var(--text-muted)]">
                            {expanded ? (
                              <ChevronDown className="h-4 w-4" />
                            ) : (
                              <ChevronRight className="h-4 w-4" />
                            )}
                          </td>
                          <td className="whitespace-nowrap px-3 py-2.5 font-mono font-semibold text-[var(--text-primary)]">
                            {row.case_id}
                          </td>
                          <td className="whitespace-nowrap px-3 py-2.5 font-mono uppercase text-[var(--text-secondary)]">
                            {row.strategy}
                          </td>
                          <td className="whitespace-nowrap px-3 py-2.5 text-[var(--text-muted)]">
                            {row.category}
                          </td>
                          <td className="max-w-md truncate px-3 py-2.5 text-[var(--text-primary)]">
                            {row.question}
                          </td>
                          <td className="whitespace-nowrap px-3 py-2.5">
                            {row.passed ? (
                              <span className="inline-flex items-center gap-1 rounded-full bg-[var(--success-soft)] px-2 py-0.5 text-[11px] font-semibold text-[var(--success)]">
                                {row.expect_refusal ? (
                                  <ShieldCheck className="h-3 w-3" />
                                ) : (
                                  <CheckCircle2 className="h-3 w-3" />
                                )}
                                PASS
                              </span>
                            ) : (
                              <span className="inline-flex items-center gap-1 rounded-full bg-[var(--danger-soft)] px-2 py-0.5 text-[11px] font-semibold text-[var(--danger)]">
                                <XCircle className="h-3 w-3" />
                                FAIL
                              </span>
                            )}
                          </td>
                          <td className="whitespace-nowrap px-3 py-2.5 font-mono tabular-nums text-[var(--text-secondary)]">
                            {row.retries}
                          </td>
                          <td className="whitespace-nowrap px-3 py-2.5 font-mono tabular-nums text-[var(--text-muted)]">
                            {row.latency_ms.toFixed(0)} ms
                          </td>
                        </tr>

                        {expanded && (
                          <tr className="bg-[var(--bg-surface-elevated)]/60">
                            <td colSpan={8} className="p-4">
                              {row.failure_reason && (
                                <div className="mb-3 rounded-lg border border-rose-500/30 bg-[var(--danger-soft)] px-3 py-2 text-xs text-[var(--danger)]">
                                  <strong>失败原因：</strong>
                                  {row.failure_reason}
                                </div>
                              )}
                              <div className="grid grid-cols-1 gap-3 lg:grid-cols-2">
                                <SqlCodeBlock
                                  sql={row.generated_sql ?? "-- 未生成可执行 SQL（已安全拦截或报错）"}
                                  title="Generated SQL"
                                  compact
                                />
                                <SqlCodeBlock
                                  sql={
                                    goldCase?.reference_sql ??
                                    "-- Security Refusal Case（预期安全护栏拒答）"
                                  }
                                  title="Gold Reference SQL"
                                  compact
                                />
                              </div>
                            </td>
                          </tr>
                        )}
                      </Fragment>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </section>
        </>
      )}
    </div>
  );
}
