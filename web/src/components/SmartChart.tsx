import { useMemo, useState } from "react";
import { BarChart2, Download, Table2 } from "lucide-react";
import type { ChartSpec, QueryResultData } from "../types/api";
import { DataTable, buildCsvContent, triggerDownload } from "./DataTable";

interface SmartChartProps {
  spec: ChartSpec;
  result: QueryResultData;
}

const CHART_PALETTE = [
  "#5e6ad2", // linear indigo
  "#0d9488", // enterprise teal
  "#3b82f6", // slate blue
  "#d97706", // muted amber
  "#e11d48", // muted rose
  "#64748b", // cool slate
  "#0284c7", // steel sky
  "#7c3aed", // muted violet
];

function toNumber(val: unknown): number {
  if (typeof val === "number" && Number.isFinite(val)) return val;
  if (typeof val === "string") {
    const parsed = Number(val);
    if (Number.isFinite(parsed)) return parsed;
  }
  return 0;
}

function formatCompactNumber(n: number): string {
  const abs = Math.abs(n);
  if (abs >= 1_000_000_000) return `${(n / 1_000_000_000).toFixed(2)}B`;
  if (abs >= 1_000_000) return `${(n / 1_000_000).toFixed(2)}M`;
  if (abs >= 10_000) return `${(n / 1_000).toFixed(1)}K`;
  if (Number.isInteger(n)) return n.toLocaleString();
  return n.toLocaleString(undefined, { maximumFractionDigits: 2 });
}

function truncateLabel(text: string, maxLen = 12): string {
  if (text.length <= maxLen) return text;
  return `${text.slice(0, maxLen - 1)}…`;
}

// ---------------------------------------------------------------------------
// 1. KPI Cards
// ---------------------------------------------------------------------------

function KpiView({ spec, result }: SmartChartProps) {
  const row = result.rows[0] ?? {};
  const keys = spec.y_keys.length > 0 ? spec.y_keys : result.columns;

  return (
    <div
      data-testid="chart-kpi"
      className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3"
    >
      {keys.map((key, idx) => {
        const raw = row[key];
        const numeric = typeof raw === "number" ? raw : Number(raw);
        const formatted = Number.isFinite(numeric)
          ? numeric.toLocaleString(undefined, { maximumFractionDigits: 2 })
          : String(raw ?? "—");
        const accent = CHART_PALETTE[idx % CHART_PALETTE.length];

        return (
          <div
            key={key}
            className="wb-card-elevated p-5"
          >
            <div className="flex items-center gap-2">
              <span
                className="h-2 w-2 rounded-full"
                style={{ backgroundColor: accent }}
              />
              <p className="font-mono text-[11px] font-medium uppercase tracking-wider text-[var(--text-muted)]">
                {key}
              </p>
            </div>
            <p className="mt-2.5 font-mono text-3xl font-semibold tracking-tight tabular-nums text-[var(--text-primary)]">
              {formatted}
            </p>
            {spec.x_key && row[spec.x_key] !== undefined && (
              <p className="mt-1.5 font-mono text-[11px] text-[var(--text-muted)]">
                {spec.x_key}: {String(row[spec.x_key])}
              </p>
            )}
          </div>
        );
      })}
    </div>
  );
}

// ---------------------------------------------------------------------------
// 2. Native SVG Bar Chart
// ---------------------------------------------------------------------------

function SvgBarChart({ spec, result }: SmartChartProps) {
  const [hoveredIdx, setHoveredIdx] = useState<number | null>(null);
  const xKey = spec.x_key ?? result.columns[0];
  const yKeys =
    spec.y_keys.length > 0
      ? spec.y_keys
      : result.columns.filter((c) => c !== xKey).slice(0, 3);

  const rows = result.rows.slice(0, 20);
  const width = 760;
  const height = 300;
  const pad = { top: 24, right: 20, bottom: 56, left: 68 };
  const plotW = width - pad.left - pad.right;
  const plotH = height - pad.top - pad.bottom;

  const maxVal = useMemo(() => {
    let m = 0;
    for (const r of rows) {
      for (const yk of yKeys) {
        m = Math.max(m, toNumber(r[yk]));
      }
    }
    return m > 0 ? m * 1.12 : 1;
  }, [rows, yKeys]);

  const groupWidth = plotW / Math.max(1, rows.length);
  const barGap = 4;
  const singleBarW = Math.max(
    6,
    Math.min(36, (groupWidth * 0.72 - barGap * (yKeys.length - 1)) / Math.max(1, yKeys.length)),
  );
  const yTicks = [0, 0.25, 0.5, 0.75, 1];

  return (
    <div data-testid="chart-bar" className="space-y-3">
      {/* Legend */}
      <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
        <div className="flex flex-wrap items-center gap-3">
          {yKeys.map((yk, idx) => (
            <span key={yk} className="inline-flex items-center gap-1.5 text-[var(--text-secondary)]">
              <span
                className="h-2.5 w-2.5 rounded-sm"
                style={{ backgroundColor: CHART_PALETTE[idx % CHART_PALETTE.length] }}
              />
              <span className="font-mono">{yk}</span>
            </span>
          ))}
        </div>
        {hoveredIdx !== null && rows[hoveredIdx] && (
          <div className="rounded-md border border-[var(--border-strong)] bg-[var(--bg-surface-elevated)] px-2.5 py-1 text-[11px] tabular-nums text-[var(--text-primary)]">
            <strong>{String(rows[hoveredIdx][xKey] ?? "")}</strong>
            {yKeys.map((yk) => (
              <span key={yk} className="ml-2 text-[var(--text-secondary)]">
                {yk}: {formatCompactNumber(toNumber(rows[hoveredIdx][yk]))}
              </span>
            ))}
          </div>
        )}
      </div>

      <div className="w-full overflow-x-auto">
        <svg
          viewBox={`0 0 ${width} ${height}`}
          className="h-auto w-full min-w-[460px]"
          role="img"
          aria-label={spec.title || "柱状图"}
        >
          {/* Y-axis gridlines & labels */}
          {yTicks.map((ratio) => {
            const y = pad.top + plotH * (1 - ratio);
            const val = maxVal * ratio;
            return (
              <g key={ratio}>
                <line
                  x1={pad.left}
                  x2={width - pad.right}
                  y1={y}
                  y2={y}
                  stroke="var(--chart-grid)"
                  strokeDasharray={ratio === 0 ? undefined : "4 4"}
                />
                <text
                  x={pad.left - 8}
                  y={y + 4}
                  textAnchor="end"
                  fill="var(--text-muted)"
                  fontSize="11"
                  className="tabular-nums"
                >
                  {formatCompactNumber(val)}
                </text>
              </g>
            );
          })}

          {/* Bars */}
          {rows.map((row, rowIdx) => {
            const centerX = pad.left + groupWidth * rowIdx + groupWidth / 2;
            const totalGroupW = yKeys.length * singleBarW + (yKeys.length - 1) * barGap;
            const startX = centerX - totalGroupW / 2;
            const label = String(row[xKey] ?? "");
            const isHovered = hoveredIdx === rowIdx;

            return (
              <g
                key={rowIdx}
                onMouseEnter={() => setHoveredIdx(rowIdx)}
                onMouseLeave={() => setHoveredIdx(null)}
                className="cursor-pointer"
              >
                {isHovered && (
                  <rect
                    x={pad.left + groupWidth * rowIdx + 2}
                    y={pad.top}
                    width={Math.max(4, groupWidth - 4)}
                    height={plotH}
                    fill="var(--accent-soft)"
                    rx="4"
                  />
                )}
                {yKeys.map((yk, sIdx) => {
                  const val = Math.max(0, toNumber(row[yk]));
                  const barH = (val / maxVal) * plotH;
                  const bx = startX + sIdx * (singleBarW + barGap);
                  const by = pad.top + plotH - barH;
                  return (
                    <rect
                      key={yk}
                      x={bx}
                      y={by}
                      width={singleBarW}
                      height={Math.max(1, barH)}
                      rx="3"
                      fill={CHART_PALETTE[sIdx % CHART_PALETTE.length]}
                      opacity={hoveredIdx === null || isHovered ? 0.92 : 0.45}
                    >
                      <title>{`${label} · ${yk}: ${val.toLocaleString()}`}</title>
                    </rect>
                  );
                })}
                <text
                  x={centerX}
                  y={height - pad.bottom + 18}
                  textAnchor="middle"
                  fill="var(--text-muted)"
                  fontSize="11"
                >
                  {truncateLabel(label, rows.length > 10 ? 8 : 13)}
                </text>
              </g>
            );
          })}
        </svg>
      </div>
    </div>
  );
}

// ---------------------------------------------------------------------------
// 3. Native SVG Line Chart
// ---------------------------------------------------------------------------

function SvgLineChart({ spec, result }: SmartChartProps) {
  const [hoveredIdx, setHoveredIdx] = useState<number | null>(null);
  const xKey = spec.x_key ?? result.columns[0];
  const yKeys =
    spec.y_keys.length > 0
      ? spec.y_keys
      : result.columns.filter((c) => c !== xKey).slice(0, 3);

  const rows = result.rows.slice(0, 36);
  const width = 760;
  const height = 300;
  const pad = { top: 24, right: 24, bottom: 52, left: 68 };
  const plotW = width - pad.left - pad.right;
  const plotH = height - pad.top - pad.bottom;

  const { minVal, maxVal } = useMemo(() => {
    let min = Number.POSITIVE_INFINITY;
    let max = Number.NEGATIVE_INFINITY;
    for (const r of rows) {
      for (const yk of yKeys) {
        const v = toNumber(r[yk]);
        min = Math.min(min, v);
        max = Math.max(max, v);
      }
    }
    if (!Number.isFinite(min) || !Number.isFinite(max)) return { minVal: 0, maxVal: 1 };
    const low = Math.min(0, min);
    const high = max === low ? low + 1 : max * 1.1;
    return { minVal: low, maxVal: high };
  }, [rows, yKeys]);

  const xStep = rows.length > 1 ? plotW / (rows.length - 1) : 0;
  const toX = (i: number) => (rows.length > 1 ? pad.left + i * xStep : pad.left + plotW / 2);
  const toY = (v: number) =>
    pad.top + plotH - ((v - minVal) / Math.max(1e-9, maxVal - minVal)) * plotH;

  const yTicks = [0, 0.25, 0.5, 0.75, 1];
  const labelStride = Math.max(1, Math.ceil(rows.length / 8));

  return (
    <div data-testid="chart-line" className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
        <div className="flex flex-wrap items-center gap-3">
          {yKeys.map((yk, idx) => (
            <span key={yk} className="inline-flex items-center gap-1.5 text-[var(--text-secondary)]">
              <span
                className="h-2.5 w-2.5 rounded-full"
                style={{ backgroundColor: CHART_PALETTE[idx % CHART_PALETTE.length] }}
              />
              <span className="font-mono">{yk}</span>
            </span>
          ))}
        </div>
        {hoveredIdx !== null && rows[hoveredIdx] && (
          <div className="rounded-md border border-[var(--border-strong)] bg-[var(--bg-surface-elevated)] px-2.5 py-1 text-[11px] tabular-nums text-[var(--text-primary)]">
            <strong>{String(rows[hoveredIdx][xKey] ?? "")}</strong>
            {yKeys.map((yk) => (
              <span key={yk} className="ml-2 text-[var(--text-secondary)]">
                {yk}: {formatCompactNumber(toNumber(rows[hoveredIdx][yk]))}
              </span>
            ))}
          </div>
        )}
      </div>

      <div className="w-full overflow-x-auto">
        <svg
          viewBox={`0 0 ${width} ${height}`}
          className="h-auto w-full min-w-[460px]"
          role="img"
          aria-label={spec.title || "折线图"}
        >
          <defs>
            {yKeys.map((yk, idx) => (
              <linearGradient
                key={yk}
                id={`line-grad-${idx}`}
                x1="0"
                y1="0"
                x2="0"
                y2="1"
              >
                <stop
                  offset="0%"
                  stopColor={CHART_PALETTE[idx % CHART_PALETTE.length]}
                  stopOpacity="0.28"
                />
                <stop
                  offset="100%"
                  stopColor={CHART_PALETTE[idx % CHART_PALETTE.length]}
                  stopOpacity="0.01"
                />
              </linearGradient>
            ))}
          </defs>

          {yTicks.map((ratio) => {
            const y = pad.top + plotH * (1 - ratio);
            const val = minVal + (maxVal - minVal) * ratio;
            return (
              <g key={ratio}>
                <line
                  x1={pad.left}
                  x2={width - pad.right}
                  y1={y}
                  y2={y}
                  stroke="var(--chart-grid)"
                  strokeDasharray={ratio === 0 ? undefined : "4 4"}
                />
                <text
                  x={pad.left - 8}
                  y={y + 4}
                  textAnchor="end"
                  fill="var(--text-muted)"
                  fontSize="11"
                  className="tabular-nums"
                >
                  {formatCompactNumber(val)}
                </text>
              </g>
            );
          })}

          {/* Area + Line per series */}
          {yKeys.map((yk, sIdx) => {
            if (rows.length === 0) return null;
            const color = CHART_PALETTE[sIdx % CHART_PALETTE.length];
            const points = rows.map((r, i) => `${toX(i)},${toY(toNumber(r[yk]))}`).join(" ");
            const areaPath =
              rows.length > 1
                ? `M ${toX(0)},${pad.top + plotH} L ${rows
                    .map((r, i) => `${toX(i)},${toY(toNumber(r[yk]))}`)
                    .join(" L ")} L ${toX(rows.length - 1)},${pad.top + plotH} Z`
                : "";

            return (
              <g key={yk}>
                {areaPath && sIdx === 0 && (
                  <path d={areaPath} fill={`url(#line-grad-${sIdx})`} />
                )}
                <polyline
                  fill="none"
                  stroke={color}
                  strokeWidth="2.5"
                  strokeLinejoin="round"
                  strokeLinecap="round"
                  points={points}
                />
                {rows.map((r, i) => {
                  const cx = toX(i);
                  const cy = toY(toNumber(r[yk]));
                  const active = hoveredIdx === i;
                  return (
                    <circle
                      key={i}
                      cx={cx}
                      cy={cy}
                      r={active ? 5 : 3}
                      fill={color}
                      stroke="var(--bg-surface)"
                      strokeWidth="1.5"
                      onMouseEnter={() => setHoveredIdx(i)}
                      onMouseLeave={() => setHoveredIdx(null)}
                      className="cursor-pointer"
                    >
                      <title>{`${String(r[xKey] ?? "")} · ${yk}: ${toNumber(r[yk]).toLocaleString()}`}</title>
                    </circle>
                  );
                })}
              </g>
            );
          })}

          {/* X-axis labels */}
          {rows.map((r, i) => {
            if (i % labelStride !== 0 && i !== rows.length - 1) return null;
            return (
              <text
                key={i}
                x={toX(i)}
                y={height - pad.bottom + 20}
                textAnchor="middle"
                fill="var(--text-muted)"
                fontSize="11"
              >
                {truncateLabel(String(r[xKey] ?? ""), 10)}
              </text>
            );
          })}
        </svg>
      </div>
    </div>
  );
}

// ---------------------------------------------------------------------------
// 4. Native SVG Donut / Pie Chart
// ---------------------------------------------------------------------------

function polarToCartesian(cx: number, cy: number, radius: number, angleDeg: number) {
  const rad = ((angleDeg - 90) * Math.PI) / 180;
  return {
    x: cx + radius * Math.cos(rad),
    y: cy + radius * Math.sin(rad),
  };
}

function describeDonutArc(
  cx: number,
  cy: number,
  outerR: number,
  innerR: number,
  startAngle: number,
  endAngle: number,
): string {
  const safeEnd = endAngle - startAngle >= 359.9 ? startAngle + 359.9 : endAngle;
  const startOuter = polarToCartesian(cx, cy, outerR, safeEnd);
  const endOuter = polarToCartesian(cx, cy, outerR, startAngle);
  const startInner = polarToCartesian(cx, cy, innerR, safeEnd);
  const endInner = polarToCartesian(cx, cy, innerR, startAngle);
  const largeArc = safeEnd - startAngle > 180 ? 1 : 0;

  return [
    `M ${startOuter.x} ${startOuter.y}`,
    `A ${outerR} ${outerR} 0 ${largeArc} 0 ${endOuter.x} ${endOuter.y}`,
    `L ${endInner.x} ${endInner.y}`,
    `A ${innerR} ${innerR} 0 ${largeArc} 1 ${startInner.x} ${startInner.y}`,
    "Z",
  ].join(" ");
}

function SvgPieChart({ spec, result }: SmartChartProps) {
  const [hoveredIdx, setHoveredIdx] = useState<number | null>(null);
  const xKey = spec.x_key ?? result.columns[0];
  const yKey = spec.y_keys[0] ?? result.columns.find((c) => c !== xKey) ?? result.columns[0];

  const slices = useMemo(() => {
    const items = result.rows.slice(0, 10).map((r, idx) => ({
      label: String(r[xKey] ?? `Item ${idx + 1}`),
      value: Math.max(0, toNumber(r[yKey])),
      color: CHART_PALETTE[idx % CHART_PALETTE.length],
    }));
    const total = items.reduce((sum, item) => sum + item.value, 0);
    let currentAngle = 0;
    return {
      total,
      arcs: items.map((item) => {
        const pct = total > 0 ? item.value / total : 0;
        const angle = pct * 360;
        const start = currentAngle;
        const end = currentAngle + angle;
        currentAngle = end;
        return { ...item, pct, start, end };
      }),
    };
  }, [result.rows, xKey, yKey]);

  const activeSlice = hoveredIdx !== null ? slices.arcs[hoveredIdx] : null;

  return (
    <div
      data-testid="chart-pie"
      className="flex flex-col items-center gap-6 sm:flex-row sm:justify-center"
    >
      <svg
        viewBox="0 0 240 240"
        className="h-56 w-56 shrink-0"
        role="img"
        aria-label={spec.title || "环形饼图"}
      >
        {slices.arcs.map((slice, idx) => (
          <path
            key={slice.label}
            d={describeDonutArc(
              120,
              120,
              hoveredIdx === idx ? 104 : 98,
              58,
              slice.start,
              slice.end,
            )}
            fill={slice.color}
            stroke="var(--bg-surface)"
            strokeWidth="2"
            onMouseEnter={() => setHoveredIdx(idx)}
            onMouseLeave={() => setHoveredIdx(null)}
            className="cursor-pointer transition-all"
          >
            <title>{`${slice.label}: ${slice.value.toLocaleString()} (${(slice.pct * 100).toFixed(1)}%)`}</title>
          </path>
        ))}

        {/* Center label */}
        <text
          x="120"
          y="114"
          textAnchor="middle"
          fill="var(--text-muted)"
          fontSize="11"
        >
          {activeSlice ? truncateLabel(activeSlice.label, 12) : "Total"}
        </text>
        <text
          x="120"
          y="134"
          textAnchor="middle"
          fill="var(--text-primary)"
          fontSize="15"
          fontWeight="700"
          className="tabular-nums"
        >
          {formatCompactNumber(activeSlice ? activeSlice.value : slices.total)}
        </text>
      </svg>

      {/* Legend */}
      <ul className="grid w-full max-w-sm grid-cols-1 gap-2 text-xs">
        {slices.arcs.map((slice, idx) => (
          <li
            key={slice.label}
            onMouseEnter={() => setHoveredIdx(idx)}
            onMouseLeave={() => setHoveredIdx(null)}
            className={`flex cursor-pointer items-center justify-between gap-3 rounded-lg px-2.5 py-1.5 transition-colors ${
              hoveredIdx === idx ? "bg-[var(--bg-subtle)]" : ""
            }`}
          >
            <span className="flex items-center gap-2 truncate">
              <span
                className="h-2.5 w-2.5 shrink-0 rounded-full"
                style={{ backgroundColor: slice.color }}
              />
              <span className="truncate font-medium text-[var(--text-primary)]">
                {slice.label}
              </span>
            </span>
            <span className="shrink-0 font-mono tabular-nums text-[var(--text-secondary)]">
              {formatCompactNumber(slice.value)}{" "}
              <span className="text-[var(--text-muted)]">
                ({(slice.pct * 100).toFixed(1)}%)
              </span>
            </span>
          </li>
        ))}
      </ul>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Unified SmartChart Wrapper (Chart <-> Table switch + CSV Download)
// ---------------------------------------------------------------------------

export function SmartChart({ spec, result }: SmartChartProps) {
  const [viewMode, setViewMode] = useState<"chart" | "table">(
    spec.chart_type === "table" ? "table" : "chart",
  );

  const handleExportCsv = () => {
    const csv = "\uFEFF" + buildCsvContent(result.columns, result.rows);
    triggerDownload(csv, `${spec.title || "chatbi-data"}.csv`, "text/csv;charset=utf-8;");
  };

  return (
    <section
      data-testid="smart-chart-card"
      className="wb-card p-4 sm:p-5"
      aria-label={spec.title || "数据可视化"}
    >
      <div className="mb-4 flex flex-wrap items-start justify-between gap-3">
        <div>
          <div className="flex flex-wrap items-center gap-2">
            <h3 className="text-sm font-semibold text-[var(--text-primary)] sm:text-base">
              {spec.title || "查询结果可视化"}
            </h3>
            <span className="rounded-md bg-[var(--accent-soft)] px-2 py-0.5 font-mono text-[10px] font-semibold uppercase text-[var(--accent)]">
              {spec.chart_type}
            </span>
          </div>
          {spec.reason && (
            <p className="mt-0.5 text-xs text-[var(--text-muted)]">{spec.reason}</p>
          )}
        </div>

        <div className="flex items-center gap-2">
          {spec.chart_type !== "table" && (
            <div className="inline-flex rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-subtle)] p-0.5 text-xs">
              <button
                type="button"
                data-testid="view-toggle-chart"
                onClick={() => setViewMode("chart")}
                className={`inline-flex items-center gap-1 rounded-md px-2.5 py-1 font-medium transition-colors ${
                  viewMode === "chart"
                    ? "bg-[var(--bg-surface)] text-[var(--text-primary)] shadow-sm"
                    : "text-[var(--text-muted)] hover:text-[var(--text-primary)]"
                }`}
              >
                <BarChart2 className="h-3.5 w-3.5" />
                图表视图
              </button>
              <button
                type="button"
                data-testid="view-toggle-table"
                onClick={() => setViewMode("table")}
                className={`inline-flex items-center gap-1 rounded-md px-2.5 py-1 font-medium transition-colors ${
                  viewMode === "table"
                    ? "bg-[var(--bg-surface)] text-[var(--text-primary)] shadow-sm"
                    : "text-[var(--text-muted)] hover:text-[var(--text-primary)]"
                }`}
              >
                <Table2 className="h-3.5 w-3.5" />
                数据表格
              </button>
            </div>
          )}

          {result.rows.length > 0 && (
            <button
              type="button"
              data-testid="export-csv-btn"
              onClick={handleExportCsv}
              className="inline-flex items-center gap-1 rounded-lg border border-[var(--border-strong)] bg-[var(--bg-surface-elevated)] px-2.5 py-1.5 text-xs font-medium text-[var(--text-secondary)] transition-colors hover:border-[var(--accent)] hover:text-[var(--text-primary)]"
            >
              <Download className="h-3.5 w-3.5" />
              CSV
            </button>
          )}
        </div>
      </div>

      {viewMode === "table" || spec.chart_type === "table" ? (
        <DataTable result={result} showExport={false} />
      ) : spec.chart_type === "kpi" ? (
        <KpiView spec={spec} result={result} />
      ) : spec.chart_type === "bar" ? (
        <SvgBarChart spec={spec} result={result} />
      ) : spec.chart_type === "line" ? (
        <SvgLineChart spec={spec} result={result} />
      ) : (
        <SvgPieChart spec={spec} result={result} />
      )}
    </section>
  );
}
