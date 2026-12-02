import type {
  ChartSpec,
  CorrectionAttempt,
  DatabaseSchemaResponse,
  EvalCase,
  EvalRunDetail,
  EvalRunRequest,
  EvalRunSummary,
  GuardVerdict,
  HealthResponse,
  QueryRequest,
  QueryResponse,
  QueryResultData,
  SandboxExecuteRequest,
  SandboxExecuteResponse,
  SchemaPruningTrace,
  SseEventPayloadMap,
  SseEventType,
  TableSchema,
} from "../types/api";
import { SSE_EVENT_TYPES } from "../types/api";

export class ApiError extends Error {
  status: number;
  detail: string;
  isRateLimit: boolean;

  constructor(status: number, detail: string) {
    super(detail);
    this.name = "ApiError";
    this.status = status;
    this.detail = detail;
    this.isRateLimit = status === 429;
  }
}

async function requireOk(response: Response): Promise<void> {
  if (!response.ok) {
    let detail = `HTTP ${response.status}`;
    try {
      const body = (await response.json()) as { detail?: string; message?: string };
      if (body?.detail) {
        detail = body.detail;
      } else if (body?.message) {
        detail = body.message;
      }
    } catch {
      try {
        const text = await response.text();
        if (text) detail = text;
      } catch {
        // ignore secondary read error
      }
    }
    throw new ApiError(response.status, detail);
  }
}

async function parseJsonOrThrow<T>(response: Response): Promise<T> {
  await requireOk(response);
  return (await response.json()) as T;
}

export async function fetchHealth(signal?: AbortSignal): Promise<HealthResponse> {
  const res = await fetch("/api/health", { signal });
  return parseJsonOrThrow<HealthResponse>(res);
}

export async function fetchSchema(signal?: AbortSignal): Promise<DatabaseSchemaResponse> {
  const res = await fetch("/api/schema", { signal });
  return parseJsonOrThrow<DatabaseSchemaResponse>(res);
}

export async function fetchTableSchema(
  tableName: string,
  signal?: AbortSignal,
): Promise<TableSchema> {
  const res = await fetch(`/api/schema/${encodeURIComponent(tableName)}`, { signal });
  return parseJsonOrThrow<TableSchema>(res);
}

export async function runQuerySync(
  request: QueryRequest,
  signal?: AbortSignal,
): Promise<QueryResponse> {
  const res = await fetch("/api/query", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(request),
    signal,
  });
  return parseJsonOrThrow<QueryResponse>(res);
}

export async function executeSandbox(
  request: SandboxExecuteRequest,
  signal?: AbortSignal,
): Promise<SandboxExecuteResponse> {
  const res = await fetch("/api/sandbox/execute", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(request),
    signal,
  });
  return parseJsonOrThrow<SandboxExecuteResponse>(res);
}

export async function fetchEvalCases(signal?: AbortSignal): Promise<EvalCase[]> {
  const res = await fetch("/api/eval/cases", { signal });
  return parseJsonOrThrow<EvalCase[]>(res);
}

export async function fetchEvalRuns(signal?: AbortSignal): Promise<EvalRunSummary[]> {
  const res = await fetch("/api/eval/runs", { signal });
  return parseJsonOrThrow<EvalRunSummary[]>(res);
}

export async function fetchEvalRunDetail(
  runId: string,
  signal?: AbortSignal,
): Promise<EvalRunDetail> {
  const res = await fetch(`/api/eval/runs/${encodeURIComponent(runId)}`, { signal });
  return parseJsonOrThrow<EvalRunDetail>(res);
}

export async function fetchEvalReport(runId: string, format: "markdown" | "html"): Promise<string> {
  const res = await fetch(`/api/eval/runs/${encodeURIComponent(runId)}/report?format=${format}`);
  await requireOk(res);
  return res.text();
}

export async function startEvalRun(
  request: EvalRunRequest,
  signal?: AbortSignal,
): Promise<EvalRunDetail> {
  const res = await fetch("/api/eval/runs", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(request),
    signal,
  });
  return parseJsonOrThrow<EvalRunDetail>(res);
}

// ---------------------------------------------------------------------------
// POST SSE Stream Parser & Consumer (fetch ReadableStream, never EventSource)
// ---------------------------------------------------------------------------

export interface ParsedSseFrame {
  event: SseEventType;
  data: unknown;
}

const VALID_SSE_EVENTS = new Set<string>(SSE_EVENT_TYPES);

/**
 * Pure incremental SSE frame parser supporting both LF and CRLF delimiters,
 * multi-line `data:` payloads, and partial chunks split across network reads.
 */
export function parseSseBuffer(buffer: string): {
  frames: ParsedSseFrame[];
  remaining: string;
} {
  const normalized = buffer.replace(/\r\n/g, "\n");
  const blocks = normalized.split("\n\n");
  const remaining = blocks.pop() ?? "";
  const frames: ParsedSseFrame[] = [];

  for (const block of blocks) {
    const trimmed = block.trim();
    if (!trimmed) continue;

    let eventName = "";
    const dataLines: string[] = [];

    for (const line of block.split("\n")) {
      if (line.startsWith(":")) continue; // SSE comment / keep-alive
      if (line.startsWith("event:")) {
        eventName = line.slice(6).trim();
      } else if (line.startsWith("data:")) {
        dataLines.push(line.slice(5).trimStart());
      }
    }

    if (!eventName || !VALID_SSE_EVENTS.has(eventName)) continue;

    const rawData = dataLines.join("\n");
    if (!rawData) continue;

    try {
      const parsed: unknown = JSON.parse(rawData);
      frames.push({
        event: eventName as SseEventType,
        data: parsed,
      });
    } catch {
      // Skip malformed JSON frame safely rather than crashing the stream
    }
  }

  return { frames, remaining };
}

export interface SseStreamHandlers {
  onSchemaPruned?: (payload: SchemaPruningTrace) => void;
  onSqlGenerated?: (payload: { attempt: number; sql: string }) => void;
  onGuardChecked?: (payload: { attempt: number; verdict: GuardVerdict }) => void;
  onCorrectionRetry?: (payload: CorrectionAttempt) => void;
  onQueryExecuted?: (payload: { attempt: number; result: QueryResultData }) => void;
  onChartReady?: (payload: ChartSpec) => void;
  onAnswerDelta?: (payload: { delta: string }) => void;
  onDone?: (payload: QueryResponse) => void;
  onError?: (payload: { message: string; code?: string }) => void;
}

function dispatchSseFrame(frame: ParsedSseFrame, handlers: SseStreamHandlers): QueryResponse | null {
  switch (frame.event) {
    case "schema_pruned":
      handlers.onSchemaPruned?.(frame.data as SseEventPayloadMap["schema_pruned"]);
      return null;
    case "sql_generated":
      handlers.onSqlGenerated?.(frame.data as SseEventPayloadMap["sql_generated"]);
      return null;
    case "guard_checked":
      handlers.onGuardChecked?.(frame.data as SseEventPayloadMap["guard_checked"]);
      return null;
    case "correction_retry":
      handlers.onCorrectionRetry?.(frame.data as SseEventPayloadMap["correction_retry"]);
      return null;
    case "query_executed":
      handlers.onQueryExecuted?.(frame.data as SseEventPayloadMap["query_executed"]);
      return null;
    case "chart_ready":
      handlers.onChartReady?.(frame.data as SseEventPayloadMap["chart_ready"]);
      return null;
    case "answer_delta":
      handlers.onAnswerDelta?.(frame.data as SseEventPayloadMap["answer_delta"]);
      return null;
    case "done": {
      const donePayload = frame.data as SseEventPayloadMap["done"];
      handlers.onDone?.(donePayload);
      return donePayload;
    }
    case "error":
      handlers.onError?.(frame.data as SseEventPayloadMap["error"]);
      return null;
  }
}

export async function streamQuery(
  request: QueryRequest,
  handlers: SseStreamHandlers,
  signal?: AbortSignal,
): Promise<QueryResponse | null> {
  const response = await fetch("/api/query/stream", {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      Accept: "text/event-stream",
    },
    body: JSON.stringify(request),
    signal,
  });

  if (!response.ok) {
    let detail = `HTTP ${response.status}`;
    try {
      const body = (await response.json()) as { detail?: string; message?: string };
      detail = body.detail ?? body.message ?? detail;
    } catch {
      // ignore
    }
    throw new ApiError(response.status, detail);
  }

  if (!response.body) {
    throw new ApiError(500, "Streaming response body is not available.");
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder("utf-8");
  let buffer = "";
  let finalResponse: QueryResponse | null = null;

  try {
    while (true) {
      const { value, done } = await reader.read();
      if (done) {
        // Flush any trailing bytes from TextDecoder
        buffer += decoder.decode();
        if (buffer.trim()) {
          const { frames } = parseSseBuffer(buffer + "\n\n");
          for (const frame of frames) {
            const doneResult = dispatchSseFrame(frame, handlers);
            if (doneResult) finalResponse = doneResult;
          }
        }
        break;
      }

      buffer += decoder.decode(value, { stream: true });
      const { frames, remaining } = parseSseBuffer(buffer);
      buffer = remaining;

      for (const frame of frames) {
        const doneResult = dispatchSseFrame(frame, handlers);
        if (doneResult) finalResponse = doneResult;
      }
    }
  } finally {
    reader.releaseLock();
  }

  return finalResponse;
}
