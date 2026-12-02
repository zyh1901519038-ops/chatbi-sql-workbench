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
        <div className="flex items-center gap-2.5">
          <div className="flex h-8 w-8 items-center justify-center rounded-lg border border-[var(--border-strong)] bg-[var(--bg-surface-elevated)] text-[var(--text-primary)]">
            <ShieldCheck className="h-4 w-4 text-[var(--accent)]" />
          </div>
          <div>
            <div className="flex items-center gap-2">
              <span className="text-sm font-semibold tracking-tight text-[var(--text-primary)]">
                ChatBI SQL Workbench
              </span>
              <span className="hidden rounded border border-[var(--border-subtle)] bg-[var(--bg-subtle)] px-1.5 py-0.5 font-mono text-[10px] font-medium text-[var(--text-secondary)] sm:inline-block">
                v0.1
              </span>
            </div>
            <p className="hidden text-[11px] text-[var(--text-muted)] md:block">
              Schema Pruning · AST Guard · Self-Correction · Eval
            </p>
          </div>
        </div>

        {/* 3 Main Tabs */}
        <nav
          aria-label="主工作台导航"
          className="flex items-center gap-0.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-app)] p-0.5"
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
                className={`flex items-center gap-1.5 rounded-md px-3 py-1.5 text-xs font-medium transition-colors ${
                  active
                    ? "border border-[var(--border-strong)] bg-[var(--bg-surface)] text-[var(--text-primary)] shadow-sm"
                    : "border border-transparent text-[var(--text-muted)] hover:text-[var(--text-primary)]"
                }`}
              >
                <Icon className={`h-3.5 w-3.5 shrink-0 ${active ? "text-[var(--accent)]" : ""}`} />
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
              className="hidden items-center gap-1.5 rounded-md border border-[var(--border-subtle)] bg-[var(--bg-surface-elevated)] px-2.5 py-1 font-mono text-[11px] font-medium text-[var(--text-secondary)] lg:inline-flex"
              title={
                health
                  ? `Public Demo 限流 ${health.demo_rate_limit_rpm} RPM · ${health.table_count} 张表 · ${health.row_count.toLocaleString()} 行`
                  : "Public Demo Mode"
              }
            >
              <span className="h-1.5 w-1.5 rounded-full bg-amber-500" />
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
          className="border-t border-[var(--border-subtle)] bg-[var(--bg-surface-elevated)] px-4 py-1.5 text-center text-[11px] text-[var(--text-muted)]"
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
