import { useEffect, useState } from "react";
import { Eye, EyeOff, KeyRound, ShieldAlert, Trash2, X } from "lucide-react";
import type { ByokConfig } from "../hooks/useByok";

interface ByokModalProps {
  open: boolean;
  config: ByokConfig;
  onSave: (next: ByokConfig) => void;
  onClear: () => void;
  onClose: () => void;
}

const PRESETS = [
  {
    name: "OpenAI (gpt-4o-mini)",
    baseUrl: "https://api.openai.com/v1",
    model: "gpt-4o-mini",
  },
  {
    name: "DeepSeek (deepseek-chat)",
    baseUrl: "https://api.deepseek.com/v1",
    model: "deepseek-chat",
  },
];

export function ByokModal({ open, config, onSave, onClear, onClose }: ByokModalProps) {
  const [apiKey, setApiKey] = useState(config.apiKey);
  const [baseUrl, setBaseUrl] = useState(config.baseUrl);
  const [model, setModel] = useState(config.model);
  const [showKey, setShowKey] = useState(false);

  useEffect(() => {
    if (open) {
      setApiKey(config.apiKey);
      setBaseUrl(config.baseUrl);
      setModel(config.model);
      setShowKey(false);
    }
  }, [open, config]);

  if (!open) return null;

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    onSave({ apiKey, baseUrl, model });
    onClose();
  };

  const handleClear = () => {
    onClear();
    setApiKey("");
    setBaseUrl("");
    setModel("");
  };

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-labelledby="byok-modal-title"
      data-testid="byok-modal"
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4 backdrop-blur-sm"
      onClick={onClose}
    >
      <div
        className="wb-card w-full max-w-lg p-6 shadow-2xl"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-start justify-between gap-3">
          <div className="flex items-center gap-2.5">
            <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-[var(--accent-soft)] text-[var(--accent)]">
              <KeyRound className="h-5 w-5" />
            </div>
            <div>
              <h2 id="byok-modal-title" className="text-base font-semibold text-[var(--text-primary)]">
                BYOK 临时模型密钥配置
              </h2>
              <p className="text-xs text-[var(--text-muted)]">
                Bring Your Own Key · 支持任何 OpenAI 兼容接口
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="关闭弹窗"
            className="rounded-lg p-1 text-[var(--text-muted)] hover:bg-[var(--bg-subtle)] hover:text-[var(--text-primary)]"
          >
            <X className="h-5 w-5" />
          </button>
        </div>

        {/* Ephemeral memory-only security notice */}
        <div className="mt-4 flex items-start gap-2.5 rounded-lg border border-emerald-500/30 bg-[var(--success-soft)] p-3 text-xs text-[var(--text-secondary)]">
          <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0 text-[var(--success)]" />
          <div>
            <strong className="font-semibold text-[var(--success)]">零持久化安全保证：</strong>
            您的 API Key 仅保存在当前浏览器标签页的 React 内存状态中，
            <strong>刷新页面即自动销毁，绝不写入 localStorage、sessionStorage 或 Cookie</strong>
            ，仅通过 POST 请求体安全透传至后端本次调用。
          </div>
        </div>

        {/* Quick provider presets */}
        <div className="mt-4">
          <span className="text-xs font-medium text-[var(--text-muted)]">快捷填充厂商预设：</span>
          <div className="mt-1.5 flex flex-wrap gap-2">
            {PRESETS.map((preset) => (
              <button
                key={preset.name}
                type="button"
                onClick={() => {
                  setBaseUrl(preset.baseUrl);
                  setModel(preset.model);
                }}
                className="rounded-lg border border-[var(--border-strong)] bg-[var(--bg-surface-elevated)] px-2.5 py-1 text-xs font-medium text-[var(--text-secondary)] transition-colors hover:border-[var(--accent)] hover:text-[var(--text-primary)]"
              >
                {preset.name}
              </button>
            ))}
          </div>
        </div>

        <form onSubmit={handleSubmit} className="mt-4 space-y-3.5">
          <div>
            <label
              htmlFor="byok-api-key"
              className="mb-1 block text-xs font-medium text-[var(--text-secondary)]"
            >
              API Key
            </label>
            <div className="relative">
              <input
                id="byok-api-key"
                type={showKey ? "text" : "password"}
                value={apiKey}
                onChange={(e) => setApiKey(e.target.value)}
                placeholder="sk-..."
                autoComplete="off"
                className="wb-input w-full rounded-lg px-3 py-2 pr-10 font-mono text-sm"
              />
              <button
                type="button"
                onClick={() => setShowKey((prev) => !prev)}
                aria-label={showKey ? "隐藏 Key" : "显示 Key"}
                className="absolute right-2.5 top-1/2 -translate-y-1/2 text-[var(--text-muted)] hover:text-[var(--text-primary)]"
              >
                {showKey ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
              </button>
            </div>
          </div>

          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <div>
              <label
                htmlFor="byok-base-url"
                className="mb-1 block text-xs font-medium text-[var(--text-secondary)]"
              >
                Base URL（可选）
              </label>
              <input
                id="byok-base-url"
                type="text"
                value={baseUrl}
                onChange={(e) => setBaseUrl(e.target.value)}
                placeholder="https://api.openai.com/v1"
                className="wb-input w-full rounded-lg px-3 py-2 font-mono text-xs"
              />
            </div>
            <div>
              <label
                htmlFor="byok-model"
                className="mb-1 block text-xs font-medium text-[var(--text-secondary)]"
              >
                Model（可选）
              </label>
              <input
                id="byok-model"
                type="text"
                value={model}
                onChange={(e) => setModel(e.target.value)}
                placeholder="gpt-4o-mini / deepseek-chat"
                className="wb-input w-full rounded-lg px-3 py-2 font-mono text-xs"
              />
            </div>
          </div>

          <div className="flex items-center justify-between pt-2">
            <button
              type="button"
              onClick={handleClear}
              className="inline-flex items-center gap-1.5 rounded-lg px-3 py-2 text-xs font-medium text-[var(--danger)] hover:bg-[var(--danger-soft)]"
            >
              <Trash2 className="h-3.5 w-3.5" />
              清除内存 Key
            </button>
            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={onClose}
                className="rounded-lg border border-[var(--border-strong)] px-3.5 py-2 text-xs font-medium text-[var(--text-secondary)] hover:bg-[var(--bg-subtle)]"
              >
                取消
              </button>
              <button
                type="submit"
                className="rounded-lg bg-[var(--accent)] px-4 py-2 text-xs font-semibold text-white shadow-sm hover:bg-[var(--accent-hover)]"
              >
                仅内存保存
              </button>
            </div>
          </div>
        </form>
      </div>
    </div>
  );
}
