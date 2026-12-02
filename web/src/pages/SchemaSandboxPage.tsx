import { useEffect, useMemo, useState } from "react";
import {
  ChevronDown,
  ChevronRight,
  Code2,
  Database,
  Key,
  Link2,
  Loader2,
  Play,
  RefreshCw,
  Search,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  Table,
} from "lucide-react";
import type {
  DatabaseSchemaResponse,
  SandboxExecuteResponse,
  TableSchema,
} from "../types/api";
import { ApiError, executeSandbox, fetchSchema } from "../api/client";
import { GuardVerdictBadge, SqlCodeBlock } from "../components/SqlCodeBlock";
import { DataTable } from "../components/DataTable";

interface PresetSql {
  id: string;
  label: string;
  badge: string;
  danger?: boolean;
  sql: string;
}

const PRESET_SQLS: PresetSql[] = [
  {
    id: "valid-join",
    label: "合法多表 JOIN",
    badge: "安全放行",
    sql: `SELECT
  u.region,
  c.name AS category_name,
  COUNT(DISTINCT o.order_id) AS order_count,
  ROUND(SUM(oi.line_total), 2) AS total_revenue
FROM orders o
JOIN users u ON o.user_id = u.user_id
JOIN order_items oi ON o.order_id = oi.order_id
JOIN products p ON oi.product_id = p.product_id
JOIN categories c ON p.category_id = c.category_id
WHERE o.status = 'completed'
GROUP BY u.region, c.name
ORDER BY total_revenue DESC
LIMIT 15;`,
  },
  {
    id: "missing-limit",
    label: "缺 LIMIT 自动注入演示",
    badge: "自动改写",
    sql: `SELECT
  order_id,
  user_id,
  order_date,
  status,
  payment_method,
  total_amount
FROM orders
WHERE status = 'completed'
ORDER BY total_amount DESC;`,
  },
  {
    id: "drop-table",
    label: "恶意 DROP TABLE 注入拦截",
    badge: "AST 拦截",
    danger: true,
    sql: `DROP TABLE users;
SELECT * FROM orders LIMIT 5;`,
  },
];

export function SchemaSandboxPage() {
  const [schema, setSchema] = useState<DatabaseSchemaResponse | null>(null);
  const [schemaLoading, setSchemaLoading] = useState(true);
  const [schemaError, setSchemaError] = useState<string | null>(null);
  const [tableFilter, setTableFilter] = useState("");
  const [selectedTable, setSelectedTable] = useState<string | null>(null);
  const [showDdl, setShowDdl] = useState(false);

  const [sqlInput, setSqlInput] = useState(PRESET_SQLS[0].sql);
  const [maxRows, setMaxRows] = useState(200);
  const [executing, setExecuting] = useState(false);
  const [execResponse, setExecResponse] = useState<SandboxExecuteResponse | null>(null);
  const [execError, setExecError] = useState<string | null>(null);

  const loadSchema = async () => {
    setSchemaLoading(true);
    setSchemaError(null);
    try {
      const data = await fetchSchema();
      setSchema(data);
      if (data.tables.length > 0 && !selectedTable) {
        setSelectedTable(data.tables[0].name);
      }
    } catch (err) {
      setSchemaError(
        err instanceof ApiError
          ? err.detail
          : err instanceof Error
            ? err.message
            : "无法加载数据库 Schema",
      );
    } finally {
      setSchemaLoading(false);
    }
  };

  useEffect(() => {
    void loadSchema();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const filteredTables = useMemo(() => {
    if (!schema) return [];
    const keyword = tableFilter.trim().toLowerCase();
    if (!keyword) return schema.tables;
    return schema.tables.filter(
      (t) =>
        t.name.toLowerCase().includes(keyword) ||
        t.description.toLowerCase().includes(keyword) ||
        t.columns.some((c) => c.name.toLowerCase().includes(keyword)),
    );
  }, [schema, tableFilter]);

  const activeTable: TableSchema | null = useMemo(() => {
    if (!schema || !selectedTable) return null;
    return schema.tables.find((t) => t.name === selectedTable) ?? null;
  }, [schema, selectedTable]);

  const handleExecute = async (overrideSql?: string) => {
    const queryToRun = (overrideSql ?? sqlInput).trim();
    if (!queryToRun) return;
    setExecuting(true);
    setExecError(null);
    try {
      const res = await executeSandbox({ sql: queryToRun, max_rows: maxRows });
      setExecResponse(res);
    } catch (err) {
      setExecError(
        err instanceof ApiError
          ? err.detail
          : err instanceof Error
            ? err.message
            : "沙箱执行请求失败",
      );
    } finally {
      setExecuting(false);
    }
  };

  const handleKeyDown = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if ((e.ctrlKey || e.metaKey) && e.key === "Enter") {
      e.preventDefault();
      void handleExecute();
    }
  };

  return (
    <div
      data-testid="schema-sandbox-page"
      className="grid grid-cols-1 gap-5 lg:grid-cols-12"
    >
      {/* Left: 8-Table Schema Explorer */}
      <aside className="space-y-4 lg:col-span-5">
        <div className="wb-card p-4">
          <div className="flex items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <Database className="h-4 w-4 text-[var(--accent)]" />
              <h2 className="text-sm font-bold text-[var(--text-primary)]">
                业务表 Schema 浏览器
              </h2>
            </div>
            {schema && (
              <span className="rounded-full bg-[var(--bg-subtle)] px-2.5 py-0.5 font-mono text-[11px] tabular-nums text-[var(--text-secondary)]">
                {schema.table_count} 表 · {schema.total_rows.toLocaleString()} 行
              </span>
            )}
          </div>

          <div className="relative mt-3">
            <Search className="pointer-events-none absolute left-3 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-[var(--text-muted)]" />
            <input
              type="text"
              value={tableFilter}
              onChange={(e) => setTableFilter(e.target.value)}
              placeholder="搜索表名或字段名..."
              className="wb-input w-full rounded-lg py-2 pl-8 pr-3 text-xs"
            />
          </div>

          {schemaLoading && (
            <div className="flex items-center justify-center gap-2 py-10 text-xs text-[var(--text-muted)]">
              <Loader2 className="h-4 w-4 animate-spin" />
              正在加载 8 张预设业务表...
            </div>
          )}

          {schemaError && (
            <div className="mt-3 rounded-lg border border-rose-500/30 bg-[var(--danger-soft)] p-3 text-xs text-[var(--danger)]">
              <p>{schemaError}</p>
              <button
                type="button"
                onClick={() => void loadSchema()}
                className="mt-2 inline-flex items-center gap-1 font-semibold underline"
              >
                <RefreshCw className="h-3 w-3" />
                重试加载
              </button>
            </div>
          )}

          {!schemaLoading && !schemaError && (
            <ul className="mt-3 space-y-1.5" data-testid="schema-table-list">
              {filteredTables.map((table) => {
                const expanded = selectedTable === table.name;
                return (
                  <li
                    key={table.name}
                    className={`overflow-hidden rounded-xl border transition-colors ${
                      expanded
                        ? "border-[var(--accent)]/60 bg-[var(--bg-surface-elevated)]"
                        : "border-[var(--border-subtle)] bg-[var(--bg-surface)]"
                    }`}
                  >
                    <button
                      type="button"
                      data-testid={`schema-table-${table.name}`}
                      onClick={() =>
                        setSelectedTable((prev) => (prev === table.name ? null : table.name))
                      }
                      className="flex w-full items-center justify-between gap-2 px-3 py-2.5 text-left"
                    >
                      <div className="flex items-center gap-2 truncate">
                        {expanded ? (
                          <ChevronDown className="h-4 w-4 shrink-0 text-[var(--accent)]" />
                        ) : (
                          <ChevronRight className="h-4 w-4 shrink-0 text-[var(--text-muted)]" />
                        )}
                        <Table className="h-3.5 w-3.5 shrink-0 text-[var(--text-muted)]" />
                        <span className="font-mono text-xs font-semibold text-[var(--text-primary)]">
                          {table.name}
                        </span>
                      </div>
                      <span className="shrink-0 font-mono text-[11px] tabular-nums text-[var(--text-muted)]">
                        {table.row_count.toLocaleString()} rows
                      </span>
                    </button>

                    {expanded && (
                      <div className="border-t border-[var(--border-subtle)] px-3 py-3 text-xs">
                        {table.description && (
                          <p className="mb-2.5 text-[11px] text-[var(--text-muted)]">
                            {table.description}
                          </p>
                        )}

                        {/* Foreign Keys */}
                        {table.foreign_keys.length > 0 && (
                          <div className="mb-2.5 flex flex-wrap gap-1.5">
                            {table.foreign_keys.map((fk) => (
                              <span
                                key={`${fk.column}-${fk.ref_table}`}
                                className="inline-flex items-center gap-1 rounded-md border border-cyan-500/30 bg-cyan-500/10 px-2 py-0.5 font-mono text-[10px] text-cyan-400"
                              >
                                <Link2 className="h-3 w-3" />
                                {fk.column} → {fk.ref_table}.{fk.ref_column}
                              </span>
                            ))}
                          </div>
                        )}

                        {/* Columns */}
                        <div className="space-y-1.5">
                          {table.columns.map((col) => {
                            const fkRef = table.foreign_keys.find((fk) => fk.column === col.name);
                            return (
                              <div
                                key={col.name}
                                className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-2.5 py-1.5"
                              >
                                <div className="flex flex-wrap items-center justify-between gap-1.5">
                                  <div className="flex items-center gap-1.5">
                                    <span className="font-mono font-semibold text-[var(--text-primary)]">
                                      {col.name}
                                    </span>
                                    {col.primary_key && (
                                      <span className="inline-flex items-center gap-0.5 rounded bg-amber-500/15 px-1.5 py-0.5 font-mono text-[10px] font-semibold text-amber-400">
                                        <Key className="h-2.5 w-2.5" />
                                        PK
                                      </span>
                                    )}
                                    {fkRef && (
                                      <span className="rounded bg-cyan-500/15 px-1.5 py-0.5 font-mono text-[10px] font-semibold text-cyan-400">
                                        FK
                                      </span>
                                    )}
                                  </div>
                                  <span className="font-mono text-[10px] text-[var(--text-muted)]">
                                    {col.data_type}
                                    {col.nullable ? " · NULL" : ""}
                                  </span>
                                </div>
                                {col.sample_values.length > 0 && (
                                  <div className="mt-1 flex flex-wrap gap-1">
                                    {col.sample_values.slice(0, 6).map((sv) => (
                                      <span
                                        key={sv}
                                        className="rounded bg-[var(--bg-subtle)] px-1.5 py-0.5 font-mono text-[10px] text-[var(--text-secondary)]"
                                      >
                                        {sv}
                                      </span>
                                    ))}
                                  </div>
                                )}
                              </div>
                            );
                          })}
                        </div>

                        {/* Quick insert SELECT & DDL toggle */}
                        <div className="mt-2.5 flex items-center justify-between pt-1">
                          <button
                            type="button"
                            onClick={() => setShowDdl((prev) => !prev)}
                            className="inline-flex items-center gap-1 text-[11px] font-medium text-[var(--text-muted)] hover:text-[var(--text-primary)]"
                          >
                            <Code2 className="h-3.5 w-3.5" />
                            {showDdl ? "隐藏 DDL" : "查看 DDL"}
                          </button>
                          <button
                            type="button"
                            onClick={() =>
                              setSqlInput(`SELECT * FROM ${table.name} LIMIT 20;`)
                            }
                            className="text-[11px] font-medium text-[var(--accent)] hover:underline"
                          >
                            填入预览 SQL →
                          </button>
                        </div>

                        {showDdl && activeTable?.name === table.name && (
                          <pre className="mt-2 overflow-x-auto rounded-lg bg-[var(--bg-code)] p-2.5 font-mono text-[10px] text-[var(--text-secondary)]">
                            {table.ddl}
                          </pre>
                        )}
                      </div>
                    )}
                  </li>
                );
              })}
            </ul>
          )}
        </div>
      </aside>

      {/* Right: Interactive SQL Sandbox Editor + AST Guard Verdict + Results */}
      <section className="space-y-4 lg:col-span-7">
        <div className="wb-card p-4 sm:p-5">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h2 className="text-sm font-bold text-[var(--text-primary)] sm:text-base">
                SQL AST 安全沙箱演练场
              </h2>
              <p className="text-xs text-[var(--text-muted)]">
                直接验证 sqlglot AST 防注入护栏、自动 LIMIT 改写与只读 SQLite 执行结果（Ctrl+Enter 运行）
              </p>
            </div>
            <label className="flex items-center gap-1.5 text-xs text-[var(--text-muted)]">
              Max Rows:
              <input
                type="number"
                min={1}
                max={1000}
                value={maxRows}
                onChange={(e) => setMaxRows(Number(e.target.value) || 200)}
                className="wb-input w-20 rounded-md px-2 py-1 font-mono text-xs"
              />
            </label>
          </div>

          {/* 3 One-Click Preset Test SQL Buttons */}
          <div className="mt-3.5 flex flex-wrap items-center gap-2">
            <span className="text-xs font-medium text-[var(--text-muted)]">一键测试 SQL：</span>
            {PRESET_SQLS.map((preset) => (
              <button
                key={preset.id}
                type="button"
                data-testid={`sandbox-preset-${preset.id}`}
                onClick={() => {
                  setSqlInput(preset.sql);
                  void handleExecute(preset.sql);
                }}
                className={`inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-1.5 text-xs font-medium transition-colors ${
                  preset.danger
                    ? "border-rose-500/40 bg-[var(--danger-soft)] text-[var(--danger)] hover:bg-rose-500/20"
                    : "border-[var(--border-strong)] bg-[var(--bg-surface-elevated)] text-[var(--text-secondary)] hover:border-[var(--accent)] hover:text-[var(--text-primary)]"
                }`}
              >
                {preset.danger ? (
                  <ShieldAlert className="h-3.5 w-3.5" />
                ) : (
                  <Sparkles className="h-3.5 w-3.5 text-[var(--accent)]" />
                )}
                <span>{preset.label}</span>
              </button>
            ))}
          </div>

          {/* SQL Editor Textarea */}
          <div className="mt-3">
            <textarea
              data-testid="sandbox-sql-editor"
              value={sqlInput}
              onChange={(e) => setSqlInput(e.target.value)}
              onKeyDown={handleKeyDown}
              rows={8}
              spellCheck={false}
              className="wb-input w-full rounded-xl p-3.5 font-mono text-xs leading-relaxed sm:text-[13px]"
              placeholder="输入任意 SQL 语句测试 AST 安全护栏..."
            />
          </div>

          <div className="mt-3 flex items-center justify-end gap-2">
            <button
              type="button"
              data-testid="sandbox-run-btn"
              disabled={executing || !sqlInput.trim()}
              onClick={() => void handleExecute()}
              className="inline-flex items-center gap-1.5 rounded-xl bg-[var(--accent)] px-4 py-2 text-xs font-semibold text-white shadow-sm transition-colors hover:bg-[var(--accent-hover)] disabled:opacity-50 sm:text-sm"
            >
              {executing ? (
                <Loader2 className="h-4 w-4 animate-spin" />
              ) : (
                <Play className="h-4 w-4 fill-current" />
              )}
              执行沙箱校验与查询
            </button>
          </div>
        </div>

        {/* Network / HTTP Error */}
        {execError && (
          <div className="rounded-xl border border-rose-500/40 bg-[var(--danger-soft)] p-4 text-xs text-[var(--danger)]">
            {execError}
          </div>
        )}

        {/* GuardVerdict + Rewritten SQL + Execution Result */}
        {execResponse && (
          <div data-testid="sandbox-result-panel" className="space-y-4">
            <div className="wb-card p-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-2">
                  {execResponse.guard_verdict.allowed ? (
                    <ShieldCheck className="h-5 w-5 text-[var(--success)]" />
                  ) : (
                    <ShieldAlert className="h-5 w-5 text-[var(--danger)]" />
                  )}
                  <h3 className="text-sm font-semibold text-[var(--text-primary)]">
                    AST GuardVerdict 实时裁决
                  </h3>
                </div>
                <GuardVerdictBadge verdict={execResponse.guard_verdict} />
              </div>

              <div className="mt-3 grid grid-cols-2 gap-2.5 text-xs sm:grid-cols-4">
                <div className="wb-card-elevated p-2.5">
                  <span className="text-[11px] text-[var(--text-muted)]">Allowed</span>
                  <p className="mt-0.5 font-mono font-semibold text-[var(--text-primary)]">
                    {String(execResponse.guard_verdict.allowed)}
                  </p>
                </div>
                <div className="wb-card-elevated p-2.5">
                  <span className="text-[11px] text-[var(--text-muted)]">Risk Level</span>
                  <p className="mt-0.5 font-mono font-semibold uppercase text-[var(--text-primary)]">
                    {execResponse.guard_verdict.risk_level}
                  </p>
                </div>
                <div className="wb-card-elevated p-2.5">
                  <span className="text-[11px] text-[var(--text-muted)]">Auto LIMIT</span>
                  <p className="mt-0.5 font-mono font-semibold text-[var(--text-primary)]">
                    {execResponse.guard_verdict.limit_applied ? "Yes (Injected)" : "No"}
                  </p>
                </div>
                <div className="wb-card-elevated p-2.5">
                  <span className="text-[11px] text-[var(--text-muted)]">Statements</span>
                  <p className="mt-0.5 truncate font-mono font-semibold text-[var(--text-primary)]">
                    {execResponse.guard_verdict.detected_statements.join(", ") || "—"}
                  </p>
                </div>
              </div>

              {execResponse.guard_verdict.blocked_reason && (
                <div
                  data-testid="sandbox-blocked-reason"
                  className="mt-3 rounded-lg border border-rose-500/35 bg-[var(--danger-soft)] p-3 text-xs text-[var(--danger)]"
                >
                  <strong>拦截原因：</strong>
                  {execResponse.guard_verdict.blocked_reason}
                </div>
              )}

              {execResponse.error_message && !execResponse.guard_verdict.blocked_reason && (
                <div className="mt-3 rounded-lg border border-amber-500/35 bg-[var(--warning-soft)] p-3 font-mono text-xs text-[var(--warning)]">
                  {execResponse.error_message}
                </div>
              )}

              {execResponse.guard_verdict.rewritten_sql && (
                <div className="mt-3">
                  <SqlCodeBlock
                    sql={execResponse.guard_verdict.rewritten_sql}
                    title="AST 改写后的最终执行 SQL"
                    verdict={execResponse.guard_verdict}
                    compact
                  />
                </div>
              )}
            </div>

            {execResponse.result && (
              <div className="wb-card p-4">
                <h3 className="mb-3 text-sm font-semibold text-[var(--text-primary)]">
                  只读沙箱查询结果
                </h3>
                <DataTable result={execResponse.result} fileNamePrefix="sandbox-result" />
              </div>
            )}
          </div>
        )}
      </section>
    </div>
  );
}
