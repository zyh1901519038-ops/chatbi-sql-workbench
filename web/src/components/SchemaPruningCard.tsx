import { Filter, Layers, Sparkles } from "lucide-react";
import type { SchemaPruningTrace } from "../types/api";

interface SchemaPruningCardProps {
  trace: SchemaPruningTrace;
}

export function SchemaPruningCard({ trace }: SchemaPruningCardProps) {
  const selectedSet = new Set(trace.selected_tables);
  const scoredEntries = Object.entries(trace.table_scores).sort((a, b) => b[1] - a[1]);
  const maxScore = Math.max(0.01, ...scoredEntries.map(([, score]) => score));
  const savedPct = Math.max(0, Math.round(trace.token_saved_pct));

  return (
    <section
      data-testid="schema-pruning-card"
      className="wb-card p-4"
      aria-label="Schema 剪枝追踪"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <div className="flex h-7 w-7 items-center justify-center rounded-lg bg-[var(--accent-soft)] text-[var(--accent)]">
            <Filter className="h-4 w-4" />
          </div>
          <div>
            <h3 className="text-xs font-semibold text-[var(--text-primary)] sm:text-sm">
              Schema 剪枝（Schema Pruning）
            </h3>
            <p className="text-[11px] text-[var(--text-muted)]">
              命中{" "}
              <strong className="tabular-nums text-[var(--text-primary)]">
                {trace.selected_tables.length}
              </strong>{" "}
              / {trace.total_tables} 张业务表 · Prompt Tokens:{" "}
              <span className="tabular-nums">{trace.tokens_pruned}</span> /{" "}
              <span className="tabular-nums">{trace.tokens_full}</span>
            </p>
          </div>
        </div>

        <span
          data-testid="token-saved-badge"
          className="inline-flex items-center gap-1 rounded-full border border-emerald-500/35 bg-[var(--success-soft)] px-2.5 py-1 text-xs font-semibold tabular-nums text-[var(--success)]"
        >
          <Sparkles className="h-3.5 w-3.5" />
          Token 节省 {savedPct}%
        </span>
      </div>

      {/* Selected Table Chips */}
      <div className="mt-3 flex flex-wrap items-center gap-1.5">
        <span className="inline-flex items-center gap-1 text-[11px] text-[var(--text-muted)]">
          <Layers className="h-3.5 w-3.5" />
          选中表：
        </span>
        {trace.selected_tables.map((table) => (
          <span
            key={table}
            className="rounded-md border border-[var(--accent)]/40 bg-[var(--accent-soft)] px-2 py-0.5 font-mono text-xs font-medium text-[var(--accent)]"
          >
            {table}
          </span>
        ))}
      </div>

      {/* Optional Relevance Score Bars */}
      {scoredEntries.length > 0 && (
        <div className="mt-3 grid grid-cols-2 gap-x-4 gap-y-1.5 sm:grid-cols-4">
          {scoredEntries.map(([table, score]) => {
            const isSelected = selectedSet.has(table);
            const widthPct = Math.min(100, Math.max(6, Math.round((score / maxScore) * 100)));
            return (
              <div key={table} className="space-y-0.5">
                <div className="flex items-center justify-between text-[11px]">
                  <span
                    className={`truncate font-mono ${
                      isSelected
                        ? "font-semibold text-[var(--text-primary)]"
                        : "text-[var(--text-muted)]"
                    }`}
                  >
                    {table}
                  </span>
                  <span className="tabular-nums text-[var(--text-muted)]">
                    {score.toFixed(2)}
                  </span>
                </div>
                <div className="h-1.5 w-full overflow-hidden rounded-full bg-[var(--bg-subtle)]">
                  <div
                    className={`h-full rounded-full transition-all ${
                      isSelected ? "bg-[var(--accent)]" : "bg-[var(--border-strong)]"
                    }`}
                    style={{ width: `${widthPct}%` }}
                  />
                </div>
              </div>
            );
          })}
        </div>
      )}
    </section>
  );
}
