import { useMemo, useState } from "react";
import { Check, Copy, ShieldAlert, ShieldCheck, Sparkles } from "lucide-react";
import type { GuardVerdict } from "../types/api";

interface SqlCodeBlockProps {
  sql: string;
  title?: string;
  verdict?: GuardVerdict | null;
  compact?: boolean;
}

const SQL_KEYWORDS = new Set([
  "SELECT",
  "FROM",
  "WHERE",
  "JOIN",
  "INNER",
  "LEFT",
  "RIGHT",
  "OUTER",
  "CROSS",
  "ON",
  "GROUP",
  "BY",
  "ORDER",
  "HAVING",
  "LIMIT",
  "OFFSET",
  "AS",
  "AND",
  "OR",
  "NOT",
  "IN",
  "IS",
  "NULL",
  "DISTINCT",
  "CASE",
  "WHEN",
  "THEN",
  "ELSE",
  "END",
  "WITH",
  "UNION",
  "ALL",
  "OVER",
  "PARTITION",
  "ASC",
  "DESC",
  "BETWEEN",
  "LIKE",
  "EXISTS",
  "DROP",
  "DELETE",
  "UPDATE",
  "INSERT",
  "ALTER",
  "CREATE",
  "TABLE",
  "PRAGMA",
  "ATTACH",
]);

const SQL_FUNCTIONS = new Set([
  "COUNT",
  "SUM",
  "AVG",
  "MIN",
  "MAX",
  "ROUND",
  "COALESCE",
  "NULLIF",
  "STRFTIME",
  "SUBSTR",
  "LOWER",
  "UPPER",
  "LAG",
  "LEAD",
  "RANK",
  "DENSE_RANK",
  "ROW_NUMBER",
  "CAST",
  "DATE",
]);

interface SqlToken {
  text: string;
  className?: string;
}

function tokenizeSql(sql: string): SqlToken[] {
  const tokens: SqlToken[] = [];
  const regex =
    /(--[^\n]*|\/\*[\s\S]*?\*\/|'(?:''|[^'])*'|"(?:""|[^"])*"|\b\d+(?:\.\d+)?\b|\b[A-Za-z_][A-Za-z0-9_]*\b|[(),;=<>!+\-*/]+)/g;

  let lastIndex = 0;
  let match: RegExpExecArray | null;

  while ((match = regex.exec(sql)) !== null) {
    if (match.index > lastIndex) {
      tokens.push({ text: sql.slice(lastIndex, match.index) });
    }
    const word = match[0];
    if (word.startsWith("--") || word.startsWith("/*")) {
      tokens.push({ text: word, className: "sql-comment" });
    } else if (word.startsWith("'") || word.startsWith('"')) {
      tokens.push({ text: word, className: "sql-str" });
    } else if (/^\d/.test(word)) {
      tokens.push({ text: word, className: "sql-num" });
    } else if (/^[A-Za-z_]/.test(word)) {
      const upper = word.toUpperCase();
      if (SQL_KEYWORDS.has(upper)) {
        tokens.push({ text: word, className: "sql-kw" });
      } else if (SQL_FUNCTIONS.has(upper)) {
        tokens.push({ text: word, className: "sql-fn" });
      } else {
        tokens.push({ text: word });
      }
    } else {
      tokens.push({ text: word, className: "sql-op" });
    }
    lastIndex = regex.lastIndex;
  }

  if (lastIndex < sql.length) {
    tokens.push({ text: sql.slice(lastIndex) });
  }
  return tokens;
}

export function GuardVerdictBadge({ verdict }: { verdict: GuardVerdict }) {
  if (!verdict.allowed) {
    return (
      <span
        data-testid="guard-badge-blocked"
        className="inline-flex items-center gap-1 rounded-full border border-rose-500/40 bg-[var(--danger-soft)] px-2.5 py-0.5 text-[11px] font-semibold text-[var(--danger)]"
      >
        <ShieldAlert className="h-3.5 w-3.5" />
        AST 拦截 ({verdict.risk_level})
      </span>
    );
  }

  if (verdict.limit_applied) {
    return (
      <span
        data-testid="guard-badge-limit"
        className="inline-flex items-center gap-1 rounded-full border border-amber-500/40 bg-[var(--warning-soft)] px-2.5 py-0.5 text-[11px] font-semibold text-[var(--warning)]"
      >
        <Sparkles className="h-3.5 w-3.5" />
        放行 · 自动注入 LIMIT 200
      </span>
    );
  }

  return (
    <span
      data-testid="guard-badge-safe"
      className="inline-flex items-center gap-1 rounded-full border border-emerald-500/40 bg-[var(--success-soft)] px-2.5 py-0.5 text-[11px] font-semibold text-[var(--success)]"
    >
      <ShieldCheck className="h-3.5 w-3.5" />
      AST 安全放行
    </span>
  );
}

export function SqlCodeBlock({ sql, title = "SQL Query", verdict, compact = false }: SqlCodeBlockProps) {
  const [copied, setCopied] = useState(false);

  const tokens = useMemo(() => tokenizeSql(sql), [sql]);

  const handleCopy = async () => {
    try {
      await navigator.clipboard.writeText(sql);
      setCopied(true);
      setTimeout(() => setCopied(false), 1800);
    } catch {
      // Clipboard API may be unavailable in non-HTTPS contexts
    }
  };

  return (
    <div className="overflow-hidden rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-code)]">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[var(--border-subtle)] bg-[var(--bg-surface-elevated)] px-3.5 py-2">
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-xs font-semibold text-[var(--text-secondary)]">{title}</span>
          {verdict && <GuardVerdictBadge verdict={verdict} />}
        </div>
        <button
          type="button"
          onClick={handleCopy}
          aria-label="复制 SQL"
          className="inline-flex items-center gap-1 rounded-md border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-2 py-1 text-[11px] font-medium text-[var(--text-secondary)] transition-colors hover:border-[var(--accent)] hover:text-[var(--text-primary)]"
        >
          {copied ? (
            <>
              <Check className="h-3.5 w-3.5 text-[var(--success)]" />
              已复制
            </>
          ) : (
            <>
              <Copy className="h-3.5 w-3.5" />
              复制 SQL
            </>
          )}
        </button>
      </div>

      <pre
        className={`overflow-x-auto font-mono leading-relaxed text-[var(--text-primary)] ${
          compact ? "p-3 text-xs" : "p-4 text-[13px]"
        }`}
      >
        <code>
          {tokens.map((token, idx) =>
            token.className ? (
              <span key={idx} className={token.className}>
                {token.text}
              </span>
            ) : (
              <span key={idx}>{token.text}</span>
            ),
          )}
        </code>
      </pre>

      {verdict && !verdict.allowed && verdict.blocked_reason && (
        <div
          data-testid="guard-blocked-alert"
          className="flex items-start gap-2 border-t border-rose-500/30 bg-[var(--danger-soft)] px-3.5 py-2.5 text-xs text-[var(--danger)]"
        >
          <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0" />
          <div>
            <span className="font-semibold">安全护栏已阻断执行：</span>
            <span>{verdict.blocked_reason}</span>
            {verdict.detected_statements.length > 0 && (
              <span className="ml-2 font-mono text-[11px] opacity-85">
                [{verdict.detected_statements.join(", ")}]
              </span>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
