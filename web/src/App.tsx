import { PRESET_TABLES } from "./types/api";

export function App() {
  return (
    <main className="min-h-screen bg-slate-950 text-slate-100 flex items-center justify-center p-6">
      <div className="max-w-lg rounded-xl border border-slate-800 bg-slate-900/70 p-6 shadow-lg">
        <h1 className="text-xl font-semibold tracking-tight">ChatBI SQL Workbench</h1>
        <p className="mt-2 text-sm text-slate-400">
          Phase 0 contracts frozen ({PRESET_TABLES.length} preset business tables).
        </p>
      </div>
    </main>
  );
}

export default App;
