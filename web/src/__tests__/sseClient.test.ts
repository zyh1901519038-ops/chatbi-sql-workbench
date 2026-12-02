import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiError, parseSseBuffer, streamQuery } from "../api/client";
import type { QueryResponse } from "../types/api";

function makeReadableStream(chunks: string[]): ReadableStream<Uint8Array> {
  const encoder = new TextEncoder();
  return new ReadableStream<Uint8Array>({
    start(controller) {
      for (const chunk of chunks) {
        controller.enqueue(encoder.encode(chunk));
      }
      controller.close();
    },
  });
}

describe("POST SSE client & parser", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("parses split SSE frames with CRLF and ignores comments", () => {
    const part1 =
      ": keepalive\r\nevent: schema_pruned\r\ndata: {\"total_tables\":8,\"selected_tables\":[\"orders\"],\"table_scores\":{\"orders\":0.95},\"tokens_full\":1000,\"tokens_pruned\":320,\"token_saved_pct\":68}\r\n\r\nevent: answer_delta\r\ndata: {\"delta\":\"Hello";
    const res1 = parseSseBuffer(part1);
    expect(res1.frames).toHaveLength(1);
    expect(res1.frames[0].event).toBe("schema_pruned");
    expect(res1.remaining).toContain("answer_delta");

    const part2 = res1.remaining + " World\"}\r\n\r\n";
    const res2 = parseSseBuffer(part2);
    expect(res2.frames).toHaveLength(1);
    expect(res2.frames[0].event).toBe("answer_delta");
    expect(res2.frames[0].data).toEqual({ delta: "Hello World" });
    expect(res2.remaining).toBe("");
  });

  it("streams POST /api/query/stream and dispatches all SSE callbacks", async () => {
    const finalPayload: QueryResponse = {
      query_id: "q-1",
      question: "Monthly GMV",
      strategy: "full",
      status: "success",
      sql: "SELECT 1 LIMIT 200",
      guard_verdict: {
        allowed: true,
        risk_level: "safe",
        blocked_reason: null,
        detected_statements: ["SELECT"],
        rewritten_sql: "SELECT 1 LIMIT 200",
        limit_applied: true,
      },
      pruning_trace: {
        total_tables: 8,
        selected_tables: ["orders"],
        table_scores: { orders: 0.92 },
        tokens_full: 1200,
        tokens_pruned: 360,
        token_saved_pct: 70,
      },
      attempts: [],
      result: {
        columns: ["month", "gmv"],
        rows: [{ month: "2025-01", gmv: 12000 }],
        row_count: 1,
        truncated: false,
        execution_ms: 4.2,
      },
      chart: {
        chart_type: "line",
        title: "Monthly GMV",
        x_key: "month",
        y_keys: ["gmv"],
        series_label: null,
        reason: "Time series detected",
      },
      answer: "GMV grew steadily.",
      error_message: null,
      total_latency_ms: 145,
      used_mock_llm: true,
    };

    const stream = makeReadableStream([
      `event: schema_pruned\ndata: ${JSON.stringify(finalPayload.pruning_trace)}\n\n`,
      `event: sql_generated\ndata: {"attempt":1,"sql":"SELECT 1"}\n\n`,
      `event: guard_checked\ndata: ${JSON.stringify({ attempt: 1, verdict: finalPayload.guard_verdict })}\n\n`,
      `event: query_executed\ndata: ${JSON.stringify({ attempt: 1, result: finalPayload.result })}\n\n`,
      `event: chart_ready\ndata: ${JSON.stringify(finalPayload.chart)}\n\n`,
      `event: answer_delta\ndata: {"delta":"GMV grew "}\n\n`,
      `event: answer_delta\ndata: {"delta":"steadily."}\n\n`,
      `event: done\ndata: ${JSON.stringify(finalPayload)}\n\n`,
    ]);

    const fetchMock = vi.fn().mockResolvedValue(
      new Response(stream, {
        status: 200,
        headers: { "Content-Type": "text/event-stream" },
      }),
    );
    vi.stubGlobal("fetch", fetchMock);

    const onSchemaPruned = vi.fn();
    const onSqlGenerated = vi.fn();
    const onGuardChecked = vi.fn();
    const onQueryExecuted = vi.fn();
    const onChartReady = vi.fn();
    const deltas: string[] = [];
    const onDone = vi.fn();

    const result = await streamQuery(
      { question: "Monthly GMV", strategy: "full", byok_api_key: "sk-test" },
      {
        onSchemaPruned,
        onSqlGenerated,
        onGuardChecked,
        onQueryExecuted,
        onChartReady,
        onAnswerDelta: ({ delta }) => deltas.push(delta),
        onDone,
      },
    );

    expect(fetchMock).toHaveBeenCalledWith(
      "/api/query/stream",
      expect.objectContaining({ method: "POST" }),
    );
    expect(onSchemaPruned).toHaveBeenCalledTimes(1);
    expect(onSqlGenerated).toHaveBeenCalledWith({ attempt: 1, sql: "SELECT 1" });
    expect(onGuardChecked).toHaveBeenCalledTimes(1);
    expect(onQueryExecuted).toHaveBeenCalledTimes(1);
    expect(onChartReady).toHaveBeenCalledTimes(1);
    expect(deltas.join("")).toBe("GMV grew steadily.");
    expect(onDone).toHaveBeenCalledTimes(1);
    expect(result?.query_id).toBe("q-1");
  });

  it("throws ApiError with isRateLimit=true on HTTP 429", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(
        new Response(JSON.stringify({ detail: "Rate limit exceeded" }), {
          status: 429,
          headers: { "Content-Type": "application/json" },
        }),
      ),
    );

    await expect(streamQuery({ question: "test" }, {})).rejects.toSatisfy((err: unknown) => {
      return err instanceof ApiError && err.status === 429 && err.isRateLimit;
    });
  });
});
