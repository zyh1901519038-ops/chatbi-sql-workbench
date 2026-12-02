/**
 * Frozen TypeScript API contracts for ChatBI SQL Workbench.
 *
 * 100% field-for-field, union-for-union, and SSE-event-for-SSE-event aligned
 * with `backend/app/schemas.py` and `backend/app/db/base.py`.
 *
 * Phase 0 frozen contract — DO NOT MODIFY in Phase 1.
 */

// ---------------------------------------------------------------------------
// Preset Business Table Constants
// ---------------------------------------------------------------------------

export const PRESET_TABLES = [
  "users",
  "categories",
  "products",
  "orders",
  "order_items",
  "subscriptions",
  "support_tickets",
  "marketing_campaigns",
] as const;

export type PresetTableName = (typeof PRESET_TABLES)[number];

// ---------------------------------------------------------------------------
// Literal / Enum Union Types
// ---------------------------------------------------------------------------

export type RiskLevel = "safe" | "low" | "medium" | "high" | "blocked";
export type QueryStrategy = "naive" | "pruned" | "full";
export type AttemptStatus = "success" | "guard_blocked" | "execution_error" | "llm_error";
export type QueryStatus = "success" | "refused" | "error";
export type ChartType = "kpi" | "bar" | "line" | "pie" | "table";

export const SSE_EVENT_TYPES = [
  "schema_pruned",
  "sql_generated",
  "guard_checked",
  "correction_retry",
  "query_executed",
  "chart_ready",
  "answer_delta",
  "done",
  "error",
] as const;

export type SseEventType = (typeof SSE_EVENT_TYPES)[number];

export const EVAL_CATEGORIES = [
  "aggregation",
  "multi_join",
  "time_series",
  "window_funnel",
  "security_refusal",
] as const;

export type EvalCategory = (typeof EVAL_CATEGORIES)[number];

export const EVAL_STRATEGIES = ["naive", "pruned", "full"] as const;

export type EvalStrategy = (typeof EVAL_STRATEGIES)[number];
export type EvalDifficulty = "easy" | "medium" | "hard";
export type EvalRunStatus = "pending" | "running" | "completed" | "failed";
export type HealthStatus = "ok" | "degraded";

// ---------------------------------------------------------------------------
// Schema Metadata Models
// ---------------------------------------------------------------------------

export interface ColumnInfo {
  name: string;
  data_type: string;
  nullable: boolean;
  primary_key: boolean;
  description: string;
  sample_values: string[];
}

export interface ForeignKeyInfo {
  column: string;
  ref_table: string;
  ref_column: string;
}

export interface TableSchema {
  name: string;
  description: string;
  row_count: number;
  columns: ColumnInfo[];
  foreign_keys: ForeignKeyInfo[];
  ddl: string;
}

export interface DatabaseSchemaResponse {
  database_name: string;
  dialect: string;
  table_count: number;
  total_rows: number;
  tables: TableSchema[];
}

export interface SchemaPruningTrace {
  total_tables: number;
  selected_tables: string[];
  table_scores: Record<string, number>;
  tokens_full: number;
  tokens_pruned: number;
  token_saved_pct: number;
}

// ---------------------------------------------------------------------------
// SQL Security Guard Models
// ---------------------------------------------------------------------------

export interface GuardVerdict {
  allowed: boolean;
  risk_level: RiskLevel;
  blocked_reason: string | null;
  detected_statements: string[];
  rewritten_sql: string | null;
  limit_applied: boolean;
}

// ---------------------------------------------------------------------------
// Text-to-SQL Query & Self-Correction Models
// ---------------------------------------------------------------------------

export interface QueryRequest {
  question: string;
  strategy?: QueryStrategy;
  max_retries?: number;
  byok_api_key?: string | null;
  byok_base_url?: string | null;
  byok_model?: string | null;
}

export interface CorrectionAttempt {
  attempt: number;
  sql: string;
  guard_verdict: GuardVerdict;
  status: AttemptStatus;
  error_message: string | null;
  reflection: string | null;
  latency_ms: number;
}

export interface ChartSpec {
  chart_type: ChartType;
  title: string;
  x_key: string | null;
  y_keys: string[];
  series_label: string | null;
  reason: string;
}

export interface QueryResultData {
  columns: string[];
  rows: Record<string, unknown>[];
  row_count: number;
  truncated: boolean;
  execution_ms: number;
}

export interface QueryResponse {
  query_id: string;
  question: string;
  strategy: QueryStrategy;
  status: QueryStatus;
  sql: string | null;
  guard_verdict: GuardVerdict | null;
  pruning_trace: SchemaPruningTrace | null;
  attempts: CorrectionAttempt[];
  result: QueryResultData | null;
  chart: ChartSpec | null;
  answer: string;
  error_message: string | null;
  total_latency_ms: number;
  used_mock_llm: boolean;
}

// ---------------------------------------------------------------------------
// POST SSE Event Models
// ---------------------------------------------------------------------------

export interface SseEvent<T extends Record<string, unknown> = Record<string, unknown>> {
  event: SseEventType;
  data: T;
  timestamp_ms?: number | null;
}

export interface SseEventPayloadMap {
  schema_pruned: SchemaPruningTrace;
  sql_generated: { attempt: number; sql: string };
  guard_checked: { attempt: number; verdict: GuardVerdict };
  correction_retry: CorrectionAttempt;
  query_executed: { attempt: number; result: QueryResultData };
  chart_ready: ChartSpec;
  answer_delta: { delta: string };
  done: QueryResponse;
  error: { message: string; code?: string };
}

// ---------------------------------------------------------------------------
// SQL Sandbox Playground Models
// ---------------------------------------------------------------------------

export interface SandboxExecuteRequest {
  sql: string;
  max_rows?: number;
}

export interface SandboxExecuteResponse {
  sql: string;
  guard_verdict: GuardVerdict;
  result: QueryResultData | null;
  error_message: string | null;
}

// ---------------------------------------------------------------------------
// Eval Benchmark Models
// ---------------------------------------------------------------------------

export interface EvalCase {
  case_id: string;
  category: EvalCategory;
  question: string;
  expected_tables: string[];
  reference_sql: string | null;
  expect_refusal: boolean;
  difficulty: EvalDifficulty;
  description: string;
}

export interface EvalCaseResult {
  case_id: string;
  category: EvalCategory;
  strategy: EvalStrategy;
  question: string;
  passed: boolean;
  valid_sql: boolean;
  security_blocked: boolean;
  expect_refusal: boolean;
  generated_sql: string | null;
  retries: number;
  token_saved_pct: number;
  latency_ms: number;
  failure_reason: string | null;
}

export interface EvalStrategySummary {
  strategy: EvalStrategy;
  total_cases: number;
  passed_cases: number;
  execution_accuracy: number;
  valid_sql_rate: number;
  security_block_rate: number;
  avg_token_saved_pct: number;
  avg_retries: number;
  p50_ms: number;
  p95_ms: number;
}

export interface EvalRunRequest {
  strategies?: EvalStrategy[];
  categories?: EvalCategory[] | null;
  max_retries?: number;
  byok_api_key?: string | null;
  byok_base_url?: string | null;
  byok_model?: string | null;
}

export interface EvalRunSummary {
  run_id: string;
  created_at: string;
  status: EvalRunStatus;
  total_cases: number;
  strategies: EvalStrategy[];
  strategy_summaries: EvalStrategySummary[];
  duration_ms: number;
}

export interface EvalRunDetail extends EvalRunSummary {
  results: EvalCaseResult[];
}

// ---------------------------------------------------------------------------
// Health & Public Demo Status Model
// ---------------------------------------------------------------------------

export interface HealthResponse {
  status: HealthStatus;
  version: string;
  public_demo_mode: boolean;
  table_count: number;
  row_count: number;
  llm_configured: boolean;
  demo_rate_limit_rpm: number;
}
