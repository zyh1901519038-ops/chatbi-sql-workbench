import {
  AlertTriangle,
  ArrowRight,
  CheckCircle2,
  Lightbulb,
  RefreshCw,
  ShieldX,
} from "lucide-react";
import type { AttemptStatus, CorrectionAttempt } from "../types/api";

interface CorrectionTimelineProps {
  attempts: CorrectionAttempt[];
}

function getStatusMeta(status: AttemptStatus) {
  switch (status) {
    case "success":
      return {
        label: "Passed",
        colorClass: "border-emerald-500/40 bg-[var(--success-soft)] text-[var(--success)]",
        icon: CheckCircle2,
      };
    case "guard_blocked":
      return {
        label: "Guard Blocked",
        colorClass: "border-rose-500/40 bg-[var(--danger-soft)] text-[var(--danger)]",
        icon: ShieldX,
      };
    case "execution_error":
      return {
        label: "Execution Error",
        colorClass: "border-amber-500/40 bg-[var(--warning-soft)] text-[var(--warning)]",
        icon: AlertTriangle,
      };
    case "llm_error":
      return {
        label: "LLM Error",
        colorClass: "border-rose-500/40 bg-[var(--danger-soft)] text-[var(--danger)]",
        icon: AlertTriangle,
      };
  }
}

export function CorrectionTimeline({ attempts }: CorrectionTimelineProps) {
  if (attempts.length === 0) return null;

  const hasCorrection = attempts.length > 1;
  const lastStatus = attempts[attempts.length - 1]?.status;
  const summaryNote = hasCorrection
    ? " · 已触发自动反思与 SQL 修复闭环"
    : lastStatus === "guard_blocked"
      ? " · 安全护栏已拦截高危请求"
      : lastStatus === "success"
        ? " · 首次生成即通过验证"
        : " · SQL 校验或执行未通过";

  return (
    <section
      data-testid="correction-timeline"
      className="wb-card p-4"
      aria-label="Self-Correction 自动修复时间轴"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <div className="flex h-7 w-7 items-center justify-center rounded-lg bg-[var(--accent-soft)] text-[var(--accent)]">
            <RefreshCw className="h-4 w-4" />
          </div>
          <div>
            <h3 className="text-xs font-semibold text-[var(--text-primary)] sm:text-sm">
              Self-Correction 执行与纠错链路
            </h3>
            <p className="text-[11px] text-[var(--text-muted)]">
              共 {attempts.length} 次尝试{summaryNote}
            </p>
          </div>
        </div>

        {/* Summary pill chain: Attempt 1 → Reflection → Attempt 2 */}
        <div className="flex flex-wrap items-center gap-1 text-[11px]">
          {attempts.map((att, idx) => {
            const meta = getStatusMeta(att.status);
            return (
              <div key={att.attempt} className="flex items-center gap-1">
                <span className={`rounded-full border px-2 py-0.5 font-medium ${meta.colorClass}`}>
                  Attempt {att.attempt} ({meta.label})
                </span>
                {att.reflection && idx < attempts.length - 1 && (
                  <>
                    <ArrowRight className="h-3 w-3 text-[var(--text-muted)]" />
                    <span className="rounded-full border border-[var(--accent)]/30 bg-[var(--accent-soft)] px-2 py-0.5 font-medium text-[var(--accent)]">
                      Reflection
                    </span>
                  </>
                )}
                {idx < attempts.length - 1 && (
                  <ArrowRight className="h-3 w-3 text-[var(--text-muted)]" />
                )}
              </div>
            );
          })}
        </div>
      </div>

      {/* Detailed vertical timeline */}
      <ol className="mt-4 space-y-3">
        {attempts.map((att) => {
          const meta = getStatusMeta(att.status);
          const StatusIcon = meta.icon;
          return (
            <li
              key={att.attempt}
              data-testid={`attempt-item-${att.attempt}`}
              className="wb-card-elevated p-3"
            >
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-2">
                  <StatusIcon className="h-4 w-4 shrink-0 text-[var(--text-secondary)]" />
                  <span className="text-xs font-semibold text-[var(--text-primary)]">
                    Attempt {att.attempt}
                  </span>
                  <span className={`rounded-full border px-2 py-0.5 text-[11px] font-medium ${meta.colorClass}`}>
                    {meta.label}
                  </span>
                </div>
                <span className="font-mono text-[11px] tabular-nums text-[var(--text-muted)]">
                  {att.latency_ms.toFixed(0)} ms
                </span>
              </div>

              {att.sql && (
                <pre className="mt-2 overflow-x-auto rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-code)] p-2.5 font-mono text-[11px] text-[var(--text-secondary)]">
                  {att.sql}
                </pre>
              )}

              {att.error_message && (
                <div className="mt-2 rounded-lg border border-rose-500/30 bg-[var(--danger-soft)] px-3 py-2 font-mono text-[11px] text-[var(--danger)]">
                  <strong>Error:</strong> {att.error_message}
                </div>
              )}

              {att.reflection && (
                <div
                  data-testid={`attempt-reflection-${att.attempt}`}
                  className="mt-2 flex items-start gap-2 rounded-lg border border-indigo-500/30 bg-[var(--accent-soft)] px-3 py-2 text-xs text-[var(--text-secondary)]"
                >
                  <Lightbulb className="mt-0.5 h-3.5 w-3.5 shrink-0 text-[var(--accent)]" />
                  <div>
                    <span className="font-semibold text-[var(--accent)]">Reflection: </span>
                    <span>{att.reflection}</span>
                  </div>
                </div>
              )}
            </li>
          );
        })}
      </ol>
    </section>
  );
}
