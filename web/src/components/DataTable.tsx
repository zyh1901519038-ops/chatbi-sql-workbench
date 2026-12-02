import { Download } from "lucide-react";
import type { QueryResultData } from "../types/api";

interface DataTableProps {
  result: QueryResultData;
  showExport?: boolean;
  fileNamePrefix?: string;
}

export function buildCsvContent(columns: string[], rows: Record<string, unknown>[]): string {
  const escapeCell = (val: unknown): string => {
    if (val === null || val === undefined) return "";
    const str = String(val);
    if (str.includes(",") || str.includes('"') || str.includes("\n")) {
      return `"${str.replace(/"/g, '""')}"`;
    }
    return str;
  };

  const header = columns.map(escapeCell).join(",");
  const body = rows.map((row) => columns.map((col) => escapeCell(row[col])).join(","));
  return [header, ...body].join("\n");
}

export function triggerDownload(content: string, filename: string, mimeType: string) {
  const blob = new Blob([content], { type: mimeType });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  URL.revokeObjectURL(url);
}

function formatCellValue(value: unknown): string {
  if (value === null || value === undefined) return "NULL";
  if (typeof value === "number") {
    if (Number.isInteger(value)) return value.toLocaleString();
    return value.toLocaleString(undefined, { maximumFractionDigits: 2 });
  }
  return String(value);
}

export function DataTable({
  result,
  showExport = true,
  fileNamePrefix = "chatbi-query-result",
}: DataTableProps) {
  const handleExportCsv = () => {
    const csv = "\uFEFF" + buildCsvContent(result.columns, result.rows);
    triggerDownload(csv, `${fileNamePrefix}.csv`, "text/csv;charset=utf-8;");
  };

  if (result.columns.length === 0) {
    return (
      <div className="rounded-lg border border-[var(--border-subtle)] p-6 text-center text-xs text-[var(--text-muted)]">
        查询执行成功，但未返回任何列。
      </div>
    );
  }

  return (
    <div data-testid="data-table" className="space-y-2">
      <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-[var(--text-muted)]">
        <div className="flex items-center gap-2">
          <span className="tabular-nums">
            共 <strong className="text-[var(--text-primary)]">{result.row_count}</strong> 行
          </span>
          <span>·</span>
          <span className="tabular-nums">耗时 {result.execution_ms.toFixed(1)} ms</span>
          {result.truncated && (
            <span className="rounded bg-[var(--warning-soft)] px-1.5 py-0.5 text-[11px] font-medium text-[var(--warning)]">
              已截断至最大行数
            </span>
          )}
        </div>
        {showExport && result.rows.length > 0 && (
          <button
            type="button"
            onClick={handleExportCsv}
            className="inline-flex items-center gap-1 rounded-md border border-[var(--border-strong)] bg-[var(--bg-surface-elevated)] px-2.5 py-1 text-[11px] font-medium text-[var(--text-secondary)] transition-colors hover:border-[var(--accent)] hover:text-[var(--text-primary)]"
          >
            <Download className="h-3.5 w-3.5" />
            导出 CSV
          </button>
        )}
      </div>

      <div className="max-h-96 overflow-auto rounded-xl border border-[var(--border-subtle)]">
        <table className="w-full border-collapse text-left text-xs">
          <thead className="sticky top-0 z-10 bg-[var(--bg-surface-elevated)]">
            <tr>
              {result.columns.map((col) => (
                <th
                  key={col}
                  className="whitespace-nowrap border-b border-[var(--border-subtle)] px-3 py-2.5 font-mono text-[11px] font-semibold text-[var(--text-secondary)]"
                >
                  {col}
                </th>
              ))}
            </tr>
          </thead>
          <tbody className="divide-y divide-[var(--border-subtle)] bg-[var(--bg-surface)]">
            {result.rows.length === 0 ? (
              <tr>
                <td
                  colSpan={result.columns.length}
                  className="px-3 py-6 text-center text-[var(--text-muted)]"
                >
                  无匹配数据行
                </td>
              </tr>
            ) : (
              result.rows.map((row, rowIdx) => (
                <tr
                  key={rowIdx}
                  className="transition-colors hover:bg-[var(--bg-subtle)]/50"
                >
                  {result.columns.map((col) => {
                    const val = row[col];
                    const isNum = typeof val === "number";
                    const isNull = val === null || val === undefined;
                    return (
                      <td
                        key={col}
                        className={`whitespace-nowrap px-3 py-2 ${
                          isNum
                            ? "font-mono tabular-nums text-[var(--text-primary)]"
                            : isNull
                              ? "italic text-[var(--text-muted)]"
                              : "text-[var(--text-secondary)]"
                        }`}
                      >
                        {formatCellValue(val)}
                      </td>
                    );
                  })}
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>
    </div>
  );
}
