import { useEffect, useState } from "react";
import type { HealthResponse } from "./types/api";
import { fetchHealth } from "./api/client";
import { useTheme } from "./hooks/useTheme";
import { useByok } from "./hooks/useByok";
import { TopNav, type WorkbenchTab } from "./components/TopNav";
import { ByokModal } from "./components/ByokModal";
import { ChatBiWorkbench } from "./pages/ChatBiWorkbench";
import { SchemaSandboxPage } from "./pages/SchemaSandboxPage";
import { EvalDashboardPage } from "./pages/EvalDashboardPage";

export function App() {
  const [activeTab, setActiveTab] = useState<WorkbenchTab>("chatbi");
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [byokModalOpen, setByokModalOpen] = useState(false);

  const { theme, toggleTheme } = useTheme("dark");
  const { config: byokConfig, isConfigured: byokConfigured, saveConfig, clearConfig, requestPayload } =
    useByok();

  useEffect(() => {
    const controller = new AbortController();
    fetchHealth(controller.signal)
      .then((res) => setHealth(res))
      .catch(() => {
        // Backend may not be running in standalone frontend preview; keep graceful defaults
      });
    return () => controller.abort();
  }, []);

  return (
    <div className="min-h-screen bg-[var(--bg-app)] text-[var(--text-primary)]">
      <TopNav
        activeTab={activeTab}
        onSelectTab={setActiveTab}
        health={health}
        byokConfigured={byokConfigured}
        onOpenByok={() => setByokModalOpen(true)}
        theme={theme}
        onToggleTheme={toggleTheme}
      />

      <main className="mx-auto max-w-[1440px] px-4 py-5 sm:px-6">
        {activeTab === "chatbi" && (
          <ChatBiWorkbench
            byokPayload={requestPayload}
            onOpenByok={() => setByokModalOpen(true)}
          />
        )}
        {activeTab === "sandbox" && <SchemaSandboxPage />}
        {activeTab === "eval" && <EvalDashboardPage byokPayload={requestPayload} />}
      </main>

      <ByokModal
        open={byokModalOpen}
        config={byokConfig}
        onSave={saveConfig}
        onClear={clearConfig}
        onClose={() => setByokModalOpen(false)}
      />
    </div>
  );
}

export default App;
