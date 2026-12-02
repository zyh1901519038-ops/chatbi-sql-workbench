import "@testing-library/jest-dom/vitest";
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import { CorrectionTimeline } from "../components/CorrectionTimeline";
import { SqlCodeBlock } from "../components/SqlCodeBlock";
import { SchemaPruningCard } from "../components/SchemaPruningCard";
import type { CorrectionAttempt, GuardVerdict, SchemaPruningTrace } from "../types/api";

describe("Trace, Guard & Pruning components", () => {
  afterEach(() => cleanup());

  it("renders Self-Correction timeline from failed Attempt 1 -> Reflection -> passed Attempt 2", () => {
    const attempts: CorrectionAttempt[] = [
      {
        attempt: 1,
        sql: "SELECT bad_col FROM orders",
        guard_verdict: {
          allowed: true,
          risk_level: "safe",
          blocked_reason: null,
          detected_statements: ["SELECT"],
          rewritten_sql: "SELECT bad_col FROM orders LIMIT 200",
          limit_applied: true,
        },
        status: "execution_error",
        error_message: "no such column: bad_col",
        reflection: "Column bad_col does not exist; use total_amount from orders instead.",
        latency_ms: 42,
      },
      {
        attempt: 2,
        sql: "SELECT SUM(total_amount) AS gmv FROM orders LIMIT 200",
        guard_verdict: {
          allowed: true,
          risk_level: "safe",
          blocked_reason: null,
          detected_statements: ["SELECT"],
          rewritten_sql: "SELECT SUM(total_amount) AS gmv FROM orders LIMIT 200",
          limit_applied: false,
        },
        status: "success",
        error_message: null,
        reflection: null,
        latency_ms: 28,
      },
    ];

    render(<CorrectionTimeline attempts={attempts} />);
    expect(screen.getByTestId("correction-timeline")).toBeInTheDocument();
    expect(screen.getByTestId("attempt-item-1")).toHaveTextContent("no such column: bad_col");
    expect(screen.getByTestId("attempt-reflection-1")).toHaveTextContent("total_amount");
    expect(screen.getByTestId("attempt-item-2")).toHaveTextContent("Passed");
  });

  it("renders AST security blocked alert and detected statements in SqlCodeBlock", () => {
    const blockedVerdict: GuardVerdict = {
      allowed: false,
      risk_level: "blocked",
      blocked_reason: "Forbidden DDL statement detected: DROP",
      detected_statements: ["DROP", "SELECT"],
      rewritten_sql: null,
      limit_applied: false,
    };

    render(<SqlCodeBlock sql="DROP TABLE users;" verdict={blockedVerdict} />);
    expect(screen.getByTestId("guard-badge-blocked")).toBeInTheDocument();
    expect(screen.getByTestId("guard-blocked-alert")).toHaveTextContent(
      "Forbidden DDL statement detected: DROP",
    );
  });

  it("renders auto-injected LIMIT badge in SqlCodeBlock", () => {
    const limitVerdict: GuardVerdict = {
      allowed: true,
      risk_level: "low",
      blocked_reason: null,
      detected_statements: ["SELECT"],
      rewritten_sql: "SELECT * FROM orders LIMIT 200",
      limit_applied: true,
    };

    render(<SqlCodeBlock sql="SELECT * FROM orders LIMIT 200" verdict={limitVerdict} />);
    expect(screen.getByTestId("guard-badge-limit")).toHaveTextContent("自动注入 LIMIT 200");
  });

  it("renders SchemaPruningCard with selected tables and green Token saved badge", () => {
    const trace: SchemaPruningTrace = {
      total_tables: 8,
      selected_tables: ["orders", "users"],
      table_scores: { orders: 0.96, users: 0.84, support_tickets: 0.12 },
      tokens_full: 1800,
      tokens_pruned: 540,
      token_saved_pct: 70,
    };

    render(<SchemaPruningCard trace={trace} />);
    expect(screen.getByTestId("schema-pruning-card")).toBeInTheDocument();
    expect(screen.getByTestId("token-saved-badge")).toHaveTextContent("Token 节省 70%");
    expect(screen.getAllByText("orders").length).toBeGreaterThanOrEqual(1);
    expect(screen.getAllByText("users").length).toBeGreaterThanOrEqual(1);
  });
});
