import type { EvalStrategy, EvalStrategySummary } from "../types/api";

interface EvalGroupedBarChartProps {
  summaries: EvalStrategySummary[];
}

const STRATEGY_COLORS: Record<EvalStrategy, { color: string; label: string }> = {
  naive: { color: "#71717a", label: "Naive (Baseline)" },
  pruned: { color: "#0d9488", label: "Schema Pruned" },
  full: { color: "#5e6ad2", label: "Full (Pruned + Guard + Self-Correction)" },
};

const METRIC_GROUPS: Array<{
  key: keyof EvalStrategySummary;
  label: string;
  toPct: (val: number) => number;
}> = [
  {
    key: "execution_accuracy",
    label: "Execution Accuracy (EX)",
    toPct: (v) => (v <= 1 ? v * 100 : v),
  },
  {
    key: "valid_sql_rate",
    label: "Valid SQL Rate",
    toPct: (v) => (v <= 1 ? v * 100 : v),
  },
  {
    key: "security_block_rate",
    label: "Security Block Rate",
    toPct: (v) => (v <= 1 ? v * 100 : v),
  },
  {
    key: "avg_token_saved_pct",
    label: "Token 节省率",
    toPct: (v) => v,
  },
];

export function EvalGroupedBarChart({ summaries }: EvalGroupedBarChartProps) {
  if (summaries.length === 0) return null;

  const width = 780;
  const height = 290;
  const pad = { top: 28, right: 20, bottom: 48, left: 52 };
  const plotW = width - pad.left - pad.right;
  const plotH = height - pad.top - pad.bottom;

  const groupW = plotW / METRIC_GROUPS.length;
  const barGap = 8;
  const barW = Math.min(34, (groupW * 0.68 - barGap * (summaries.length - 1)) / summaries.length);
  const yTicks = [0, 25, 50, 75, 100];

  const maxP95 = Math.max(10, ...summaries.map((s) => s.p95_ms));

  return (
    <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
      {/* Main 4-metric Grouped Bar Chart */}
      <div data-testid="eval-grouped-bar-chart" className="wb-card p-4 lg:col-span-2">
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          <div>
            <h3 className="text-sm font-semibold text-[var(--text-primary)]">
              三策略核心指标对比（%）
            </h3>
            <p className="text-xs text-[var(--text-muted)]">
              Naive vs Schema Pruned vs Full (AST Guard + Self-Correction)
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-3 text-xs">
            {summaries.map((s) => (
              <span
                key={s.strategy}
                className="inline-flex items-center gap-1.5 text-[var(--text-secondary)]"
              >
                <span
                  className="h-2.5 w-2.5 rounded-sm"
                  style={{ backgroundColor: STRATEGY_COLORS[s.strategy].color }}
                />
                {STRATEGY_COLORS[s.strategy].label}
              </span>
            ))}
          </div>
        </div>

        <div className="w-full overflow-x-auto">
          <svg
            viewBox={`0 0 ${width} ${height}`}
            className="h-auto w-full min-w-[500px]"
            role="img"
            aria-label="三策略评测对比分组柱状图"
          >
            {yTicks.map((tick) => {
              const y = pad.top + plotH * (1 - tick / 100);
              return (
                <g key={tick}>
                  <line
                    x1={pad.left}
                    x2={width - pad.right}
                    y1={y}
                    y2={y}
                    stroke="var(--chart-grid)"
                    strokeDasharray={tick === 0 ? undefined : "4 4"}
                  />
                  <text
                    x={pad.left - 8}
                    y={y + 4}
                    textAnchor="end"
                    fill="var(--text-muted)"
                    fontSize="11"
                    className="tabular-nums"
                  >
                    {tick}%
                  </text>
                </g>
              );
            })}

            {METRIC_GROUPS.map((group, gIdx) => {
              const centerX = pad.left + gIdx * groupW + groupW / 2;
              const totalBarsW = summaries.length * barW + (summaries.length - 1) * barGap;
              const startX = centerX - totalBarsW / 2;

              return (
                <g key={group.key}>
                  {summaries.map((summary, sIdx) => {
                    const rawVal = Number(summary[group.key] ?? 0);
                    const pct = Math.max(0, Math.min(100, group.toPct(rawVal)));
                    const barH = (pct / 100) * plotH;
                    const x = startX + sIdx * (barW + barGap);
                    const y = pad.top + plotH - barH;
                    const color = STRATEGY_COLORS[summary.strategy].color;

                    return (
                      <g key={summary.strategy}>
                        <rect
                          x={x}
                          y={y}
                          width={barW}
                          height={Math.max(2, barH)}
                          rx="4"
                          fill={color}
                        >
                          <title>{`${summary.strategy} · ${group.label}: ${pct.toFixed(1)}%`}</title>
                        </rect>
                        <text
                          x={x + barW / 2}
                          y={Math.max(pad.top - 4, y - 6)}
                          textAnchor="middle"
                          fill="var(--text-secondary)"
                          fontSize="10"
                          fontWeight="600"
                          className="tabular-nums"
                        >
                          {pct.toFixed(0)}%
                        </text>
                      </g>
                    );
                  })}
                  <text
                    x={centerX}
                    y={height - pad.bottom + 22}
                    textAnchor="middle"
                    fill="var(--text-secondary)"
                    fontSize="11"
                    fontWeight="500"
                  >
                    {group.label}
                  </text>
                </g>
              );
            })}
          </svg>
        </div>
      </div>

      {/* Latency Comparison Card */}
      <div data-testid="eval-latency-card" className="wb-card flex flex-col justify-between p-4">
        <div>
          <h3 className="text-sm font-semibold text-[var(--text-primary)]">P50 / P95 延迟对比</h3>
          <p className="text-xs text-[var(--text-muted)]">单位：毫秒 (ms)</p>

          <div className="mt-4 space-y-4">
            {summaries.map((s) => {
              const p50Pct = Math.min(100, (s.p50_ms / maxP95) * 100);
              const p95Pct = Math.min(100, (s.p95_ms / maxP95) * 100);
              const color = STRATEGY_COLORS[s.strategy].color;

              return (
                <div key={s.strategy} className="space-y-1.5">
                  <div className="flex items-center justify-between text-xs">
                    <span className="font-semibold capitalize text-[var(--text-primary)]">
                      {s.strategy}
                    </span>
                    <span className="font-mono text-[11px] tabular-nums text-[var(--text-muted)]">
                      P50 {s.p50_ms.toFixed(0)}ms · P95 {s.p95_ms.toFixed(0)}ms
                    </span>
                  </div>
                  <div className="space-y-1">
                    <div className="h-2 w-full overflow-hidden rounded-full bg-[var(--bg-subtle)]">
                      <div
                        className="h-full rounded-full opacity-60"
                        style={{ width: `${Math.max(4, p50Pct)}%`, backgroundColor: color }}
                      />
                    </div>
                    <div className="h-2 w-full overflow-hidden rounded-full bg-[var(--bg-subtle)]">
                      <div
                        className="h-full rounded-full"
                        style={{ width: `${Math.max(4, p95Pct)}%`, backgroundColor: color }}
                      />
                    </div>
                  </div>
                </div>
              );
            })}
          </div>
        </div>

        <div className="mt-4 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface-elevated)] p-3 text-[11px] text-[var(--text-muted)]">
          浅色条代表 <strong className="text-[var(--text-secondary)]">P50 中位延迟</strong>，深色条代表{" "}
          <strong className="text-[var(--text-secondary)]">P95 长尾延迟</strong>（含 Self-Correction 重试耗时）。
        </div>
      </div>
    </div>
  );
}
