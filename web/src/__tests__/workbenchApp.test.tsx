import "@testing-library/jest-dom/vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { App } from "../App";
import type {
  DatabaseSchemaResponse,
  EvalCase,
  EvalRunDetail,
  HealthResponse,
  SandboxExecuteResponse,
} from "../types/api";

const MOCK_HEALTH: HealthResponse = {
  status: "ok",
  version: "0.1.0",
  public_demo_mode: true,
  table_count: 8,
  row_count: 10090,
  llm_configured: false,
  demo_rate_limit_rpm: 20,
};

const MOCK_SCHEMA: DatabaseSchemaResponse = {
  database_name: "chatbi_demo.db",
  dialect: "sqlite",
  table_count: 2,
  total_rows: 3000,
  tables: [
    {
      name: "users",
      description: "SaaS + E-Commerce customers",
      row_count: 500,
      columns: [
        {
          name: "user_id",
          data_type: "INTEGER",
          nullable: false,
          primary_key: true,
          description: "Primary key",
          sample_values: ["1", "2"],
        },
        {
          name: "region",
          data_type: "TEXT",
          nullable: false,
          primary_key: false,
          description: "Region",
          sample_values: ["NA", "APAC", "EMEA"],
        },
      ],
      foreign_keys: [],
      ddl: "CREATE TABLE users (user_id INTEGER PRIMARY KEY, region TEXT NOT NULL);",
    },
    {
      name: "orders",
      description: "Order headers",
      row_count: 2500,
      columns: [
        {
          name: "order_id",
          data_type: "INTEGER",
          nullable: false,
          primary_key: true,
          description: "Order ID",
          sample_values: ["101"],
        },
      ],
      foreign_keys: [{ column: "user_id", ref_table: "users", ref_column: "user_id" }],
      ddl: "CREATE TABLE orders (order_id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL);",
    },
  ],
};

const MOCK_SANDBOX_BLOCKED: SandboxExecuteResponse = {
  sql: "DROP TABLE users;",
  guard_verdict: {
    allowed: false,
    risk_level: "blocked",
    blocked_reason: "DDL statement DROP is forbidden in read-only sandbox",
    detected_statements: ["DROP"],
    rewritten_sql: null,
    limit_applied: false,
  },
  result: null,
  error_message: "DDL statement DROP is forbidden in read-only sandbox",
};

const MOCK_EVAL_CASES: EvalCase[] = [
  {
    case_id: "agg-01",
    category: "aggregation",
    question: "Total GMV across completed orders",
    expected_tables: ["orders"],
    reference_sql: "SELECT SUM(total_amount) FROM orders WHERE status = 'completed'",
    expect_refusal: false,
    difficulty: "easy",
    description: "Basic aggregation",
  },
];

const MOCK_EVAL_DETAIL: EvalRunDetail = {
  run_id: "run-demo-01",
  created_at: "2026-12-02T12:00:00Z",
  status: "completed",
  total_cases: 1,
  strategies: ["naive", "pruned", "full"],
  duration_ms: 420,
  strategy_summaries: [
    {
      strategy: "naive",
      total_cases: 1,
      passed_cases: 0,
      execution_accuracy: 0.6,
      valid_sql_rate: 0.72,
      security_block_rate: 0.4,
      avg_token_saved_pct: 0,
      avg_retries: 0,
      p50_ms: 90,
      p95_ms: 150,
    },
    {
      strategy: "pruned",
      total_cases: 1,
      passed_cases: 1,
      execution_accuracy: 0.8,
      valid_sql_rate: 0.88,
      security_block_rate: 0.8,
      avg_token_saved_pct: 62.5,
      avg_retries: 0,
      p50_ms: 70,
      p95_ms: 120,
    },
    {
      strategy: "full",
      total_cases: 1,
      passed_cases: 1,
      execution_accuracy: 0.96,
      valid_sql_rate: 1.0,
      security_block_rate: 1.0,
      avg_token_saved_pct: 64.0,
      avg_retries: 0.3,
      p50_ms: 110,
      p95_ms: 210,
    },
  ],
  results: [
    {
      case_id: "agg-01",
      category: "aggregation",
      strategy: "naive",
      question: "Total GMV across completed orders",
      passed: false,
      valid_sql: false,
      security_blocked: false,
      expect_refusal: false,
      generated_sql: "SELECT SUM(amount) FROM orders",
      retries: 0,
      token_saved_pct: 0,
      latency_ms: 95,
      failure_reason: "no such column: amount",
    },
    {
      case_id: "agg-01",
      category: "aggregation",
      strategy: "full",
      question: "Total GMV across completed orders",
      passed: true,
      valid_sql: true,
      security_blocked: false,
      expect_refusal: false,
      generated_sql: "SELECT SUM(total_amount) FROM orders WHERE status = 'completed' LIMIT 200",
      retries: 1,
      token_saved_pct: 64,
      latency_ms: 115,
      failure_reason: null,
    },
  ],
};

describe("Workbench App integration & 3-tab flows", () => {
  beforeEach(() => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        const method = init?.method ?? "GET";

        if (url === "/api/health") {
          return new Response(JSON.stringify(MOCK_HEALTH), { status: 200 });
        }
        if (url === "/api/schema") {
          return new Response(JSON.stringify(MOCK_SCHEMA), { status: 200 });
        }
        if (url === "/api/sandbox/execute" && method === "POST") {
          return new Response(JSON.stringify(MOCK_SANDBOX_BLOCKED), { status: 200 });
        }
        if (url === "/api/eval/cases") {
          return new Response(JSON.stringify(MOCK_EVAL_CASES), { status: 200 });
        }
        if (url === "/api/eval/runs" && method === "GET") {
          return new Response(JSON.stringify([]), { status: 200 });
        }
        if (url === "/api/eval/runs" && method === "POST") {
          return new Response(JSON.stringify(MOCK_EVAL_DETAIL), { status: 200 });
        }
        return new Response(JSON.stringify({ detail: "Not mocked" }), { status: 404 });
      }),
    );
  });

  afterEach(() => {
    cleanup();
    vi.restoreAllMocks();
    localStorage.clear();
  });

  it("renders TopNav with PUBLIC_DEMO_MODE badge and switches across all 3 workbench tabs", async () => {
    render(<App />);
    expect(screen.getByTestId("chatbi-workbench")).toBeInTheDocument();
    expect(screen.getByTestId("public-demo-badge")).toHaveTextContent("PUBLIC_DEMO_MODE");

    fireEvent.click(screen.getByTestId("nav-tab-sandbox"));
    expect(await screen.findByTestId("schema-sandbox-page")).toBeInTheDocument();

    fireEvent.click(screen.getByTestId("nav-tab-eval"));
    expect(await screen.findByTestId("eval-dashboard-page")).toBeInTheDocument();

    fireEvent.click(screen.getByTestId("nav-tab-chatbi"));
    expect(screen.getByTestId("chatbi-workbench")).toBeInTheDocument();
  });

  it("toggles dark and light theme via data-theme attribute", () => {
    render(<App />);
    expect(document.documentElement.dataset.theme).toBe("dark");

    fireEvent.click(screen.getByTestId("theme-toggle"));
    expect(document.documentElement.dataset.theme).toBe("light");

    fireEvent.click(screen.getByTestId("theme-toggle"));
    expect(document.documentElement.dataset.theme).toBe("dark");
  });

  it("saves BYOK key strictly in React memory state without touching localStorage", () => {
    const setItemSpy = vi.spyOn(Storage.prototype, "setItem");
    render(<App />);

    fireEvent.click(screen.getByTestId("byok-trigger"));
    expect(screen.getByTestId("byok-modal")).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText("API Key"), {
      target: { value: "sk-ephemeral-memory-only" },
    });
    fireEvent.click(screen.getByRole("button", { name: "仅内存保存" }));

    expect(screen.getByTestId("byok-trigger")).toHaveTextContent("BYOK 已启用");
    expect(setItemSpy).not.toHaveBeenCalled();
    expect(localStorage.length).toBe(0);
  });

  it("loads tables in Schema Sandbox and displays AST Guard block verdict on DROP TABLE", async () => {
    render(<App />);
    fireEvent.click(screen.getByTestId("nav-tab-sandbox"));

    expect(await screen.findByTestId("schema-table-users")).toBeInTheDocument();
    expect(screen.getByTestId("schema-table-orders")).toBeInTheDocument();

    fireEvent.click(screen.getByTestId("sandbox-preset-drop-table"));

    await waitFor(() => {
      expect(screen.getByTestId("sandbox-blocked-reason")).toHaveTextContent(
        "DDL statement DROP is forbidden in read-only sandbox",
      );
    });
  });

  it("triggers Eval run, renders native SVG grouped bar chart, and expands Bad-case Gold SQL diff", async () => {
    render(<App />);
    fireEvent.click(screen.getByTestId("nav-tab-eval"));

    const runBtn = await screen.findByTestId("eval-run-btn");
    fireEvent.click(runBtn);

    expect(await screen.findByTestId("eval-grouped-bar-chart")).toBeInTheDocument();
    expect(screen.getByTestId("eval-latency-card")).toBeInTheDocument();

    // Expand bad-case row to inspect Generated SQL vs Gold Reference SQL
    const badRow = screen.getByTestId("eval-row-agg-01-naive");
    fireEvent.click(badRow);
    expect(screen.getByText("Generated SQL")).toBeInTheDocument();
    expect(screen.getByText("Gold Reference SQL")).toBeInTheDocument();
    expect(screen.getByText(/no such column: amount/)).toBeInTheDocument();
  });
});
