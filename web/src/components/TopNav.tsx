import {
  BarChart3,
  Database,
  KeyRound,
  Moon,
  ShieldCheck,
  Sparkles,
  Sun,
} from "lucide-react";
import type { HealthResponse } from "../types/api";
import type { ThemeMode } from "../hooks/useTheme";

export type WorkbenchTab = "chatbi" | "sandbox" | "eval";

interface TopNavProps {
  activeTab: WorkbenchTab;
  onSelectTab: (tab: WorkbenchTab) => void;
  health: HealthResponse | null;
  byokConfigured: boolean;
  onOpenByok: () => void;
  theme: ThemeMode;
  onToggleTheme: () => void;
}

const NAV_ITEMS: Array<{
  id: WorkbenchTab;
  label: string;
  shortLabel: string;
  icon: typeof Sparkles;
}> = [
  { id: "chatbi", label: "智能问数工作台", shortLabel: "ChatBI", icon: Sparkles },
  { id: "sandbox", label: "Schema & SQL 沙箱", shortLabel: "Sandbox", icon: Database },
  { id: "eval", label: "Eval 评测看板", shortLabel: "Eval", icon: BarChart3 },
];

export function TopNav({
  activeTab,
  onSelectTab,
  health,
  byokConfigured,
  onOpenByok,
  theme,
  onToggleTheme,
}: TopNavProps) {
  const isDemoMode = health?.public_demo_mode ?? true;

  return (
    <header className="sticky top-0 z-30 border-b border-[var(--border-subtle)] bg-[var(--bg-surface)]/90 backdrop-blur-md">
      <div className="mx-auto flex max-w-[1440px] flex-wrap items-center justify-between gap-3 px-4 py-3 sm:px-6">
        {/* Brand */}
        <div className="flex items-center gap-3">
          <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-gradient-to-br from-indigo-500 to-cyan-500 text-white shadow-sm">
            <ShieldCheck className="h-5 w-5" />
          </div>
          <div>
            <div className="flex items-center gap-2">
              <span className="text-sm font-bold tracking-tight text-[var(--text-primary)] sm:text-base">
                ChatBI SQL Workbench
              </span>
              <span className="hidden rounded-md bg-[var(--accent-soft)] px-1.5 py-0.5 text-[10px] font-semibold uppercase tracking-wider text-[var(--accent)] sm:inline-block">
                B3
              </span>
            </div>
            <p className="hidden text-[11px] text-[var(--text-muted)] md:block">
              Schema Pruning · AST Guard · Self-Correction · 25-Case Eval
            </p>
          </div>
        </div>

        {/* 3 Main Tabs */}
        <nav
          aria-label="主工作台导航"
          className="flex items-center gap-1 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-subtle)]/70 p-1"
        >
          {NAV_ITEMS.map((item) => {
            const Icon = item.icon;
            const active = activeTab === item.id;
            return (
              <button
                key={item.id}
                type="button"
                role="tab"
                aria-selected={active}
                data-testid={`nav-tab-${item.id}`}
                onClick={() => onSelectTab(item.id)}
                className={`flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-medium transition-all sm:text-sm ${
                  active
                    ? "bg-[var(--accent)] text-white shadow-sm"
                    : "text-[var(--text-secondary)] hover:bg-[var(--bg-surface)] hover:text-[var(--text-primary)]"
                }`}
              >
                <Icon className="h-4 w-4 shrink-0" />
                <span className="hidden sm:inline">{item.label}</span>
                <span className="sm:hidden">{item.shortLabel}</span>
              </button>
            );
          })}
        </nav>

        {/* Right Status + Controls */}
        <div className="flex items-center gap-2">
          {isDemoMode && (
            <span
              data-testid="public-demo-badge"
              className="hidden items-center gap-1.5 rounded-full border border-amber-500/30 bg-[var(--warning-soft)] px-2.5 py-1 text-[11px] font-semibold text-[var(--warning)] lg:inline-flex"
              title={
                health
                  ? `Public Demo 限流 ${health.demo_rate_limit_rpm} RPM · ${health.table_count} 张表 · ${health.row_count.toLocaleString()} 行`
                  : "Public Demo Mode"
              }
            >
              <span className="h-1.5 w-1.5 rounded-full bg-amber-400 animate-pulse" />
              PUBLIC_DEMO_MODE
            </span>
          )}

          <button
            type="button"
            data-testid="byok-trigger"
            onClick={onOpenByok}
            className={`inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-1.5 text-xs font-medium transition-colors ${
              byokConfigured
                ? "border-emerald-500/40 bg-[var(--success-soft)] text-[var(--success)]"
                : "border-[var(--border-strong)] bg-[var(--bg-surface-elevated)] text-[var(--text-secondary)] hover:border-[var(--accent)] hover:text-[var(--text-primary)]"
            }`}
          >
            <KeyRound className="h-3.5 w-3.5" />
            <span>{byokConfigured ? "BYOK 已启用" : "BYOK Key"}</span>
          </button>

          <button
            type="button"
            data-testid="theme-toggle"
            onClick={onToggleTheme}
            aria-label={theme === "dark" ? "切换到亮色主题" : "切换到暗色主题"}
            className="inline-flex h-8 w-8 items-center justify-center rounded-lg border border-[var(--border-strong)] bg-[var(--bg-surface-elevated)] text-[var(--text-secondary)] transition-colors hover:border-[var(--accent)] hover:text-[var(--text-primary)]"
          >
            {theme === "dark" ? <Sun className="h-4 w-4" /> : <Moon className="h-4 w-4" />}
          </button>
        </div>
      </div>

      {/* Public Demo Info Banner */}
      {isDemoMode && (
        <div
          data-testid="public-demo-banner"
          className="border-t border-[var(--border-subtle)] bg-[var(--accent-soft)]/50 px-4 py-1.5 text-center text-xs text-[var(--text-secondary)]"
        >
          <span>
            当前处于 <strong className="font-semibold text-[var(--text-primary)]">Public Demo 模式</strong>
            {health
              ? `（内置 ${health.table_count} 张业务表 / ${health.row_count.toLocaleString()} 行数据 · 公共限流 ${health.demo_rate_limit_rpm} req/min）`
              : "（内置 8 张电商+SaaS 业务表与只读 SQLite 沙箱）"}
            。
          </span>{" "}
          {byokConfigured ? (
            <span className="font-medium text-[var(--success)]">
              已使用您的内存级 BYOK Key，解除公共限流。
            </span>
          ) : (
            <button
              type="button"
              onClick={onOpenByok}
              className="font-medium text-[var(--accent)] underline underline-offset-2 hover:text-[var(--accent-hover)]"
            >
              临时配置自己的 OpenAI / DeepSeek Key（仅内存保存，刷新即焚）
            </button>
          )}
        </div>
      )}
    </header>
  );
}
