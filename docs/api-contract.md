# ChatBI SQL Workbench — Frozen API Contract & Architecture Boundaries (Phase 0)

> **Status**: FROZEN in Phase 0 (`b3-phase0`).
> All Phase 1 packages (A / B / C / D) MUST treat `backend/app/schemas.py`, `backend/app/db/base.py`, `backend/app/engine/base.py`, `web/src/types/api.ts`, and this document as **read-only contracts**.

---

## 1. System Overview

**ChatBI SQL Workbench (B3)** is an enterprise Text-to-SQL & intelligent data analytics workbench designed for single-container deployment (FastAPI backend serving the built React/Vite SPA on Render free tier).

Key capabilities:
- **Schema Pruning**: Ranks and selects relevant tables from the 8 preset business tables, reporting token savings (`SchemaPruningTrace`).
- **SQL AST Security Guard**: Uses `sqlglot` AST inspection to block DML/DDL/multi-statement/PRAGMA/ATTACH injection attempts and automatically enforce `LIMIT` caps (`GuardVerdict`).
- **Self-Correction Loop**: Automatically reflects on execution errors or guard rejections and retries SQL generation up to `max_retries` (`CorrectionAttempt`).
- **Auto Chart Inference**: Recommends visualization specs (`kpi`, `bar`, `line`, `pie`, `table`) from result shapes (`ChartSpec`).
- **POST SSE Streaming**: Real-time step-by-step trace streaming over `POST /api/query/stream`.
- **SQL Sandbox Playground**: Direct read-only SQL testing with live AST guard inspection.
- **25-Case Eval Workbench**: Multi-strategy benchmark (`naive` vs `pruned` vs `full`) across 5 categories (`aggregation`, `multi_join`, `time_series`, `window_funnel`, `security_refusal`).
- **Public Demo Mode + BYOK**: Rate-limited public demo with optional user-supplied OpenAI-compatible credentials (`byok_api_key`, `byok_base_url`, `byok_model`).

---

## 2. REST & SSE Endpoints

Base URL prefix: `/api` (all JSON payloads use UTF-8 `application/json`, `snake_case` keys).

### 2.1 Health & Public Demo Status
- **`GET /api/health`**
  - **Response `200 OK`**: `HealthResponse`
  ```json
  {
    "status": "ok",
    "version": "0.1.0",
    "public_demo_mode": true,
    "table_count": 8,
    "row_count": 12450,
    "llm_configured": true,
    "demo_rate_limit_rpm": 20
  }
  ```

### 2.2 Database Schema Metadata
- **`GET /api/schema`**
  - **Response `200 OK`**: `DatabaseSchemaResponse`
  - Returns all 8 preset tables with columns, foreign keys, sample values, row counts, and DDL statements.
- **`GET /api/schema/{table_name}`**
  - **Response `200 OK`**: `TableSchema`
  - **Response `404 Not Found`**: `{ "detail": "Table '<table_name>' not found" }`

### 2.3 Text-to-SQL Query (Synchronous)
- **`POST /api/query`**
  - **Request Body**: `QueryRequest`
    - `question` (`string`, 1..2000 chars)
    - `strategy` (`"naive" | "pruned" | "full"`, default `"full"`)
    - `max_retries` (`int`, 0..5, default `3`)
    - `byok_api_key` (`string | null`, optional)
    - `byok_base_url` (`string | null`, optional)
    - `byok_model` (`string | null`, optional)
  - **Response `200 OK`**: `QueryResponse`
  - **Response `429 Too Many Requests`**: Rate limit exceeded in `public_demo_mode` (unless valid BYOK key is supplied).

### 2.4 Text-to-SQL Query (POST SSE Stream)
- **`POST /api/query/stream`**
  - **Request Body**: `QueryRequest`
  - **Response `200 OK`**: `Content-Type: text/event-stream; charset=utf-8`
  - Headers: `Cache-Control: no-cache`, `Connection: keep-alive`, `X-Accel-Buffering: no`.
  - See Section 3 for the exact SSE event protocol.

### 2.5 SQL Sandbox Playground
- **`POST /api/sandbox/execute`**
  - **Request Body**: `SandboxExecuteRequest` (`{ "sql": "...", "max_rows": 200 }`)
  - **Response `200 OK`**: `SandboxExecuteResponse`
  - Note: Blocked SQL returns HTTP `200` with `guard_verdict.allowed = false`, `result = null`, and `error_message` populated so the UI can inspect the AST verdict cleanly.

### 2.6 Eval Benchmark Engine
- **`GET /api/eval/cases`**
  - **Response `200 OK`**: `list[EvalCase]` (25 preset evaluation cases across 5 categories).
- **`POST /api/eval/runs`**
  - **Request Body**: `EvalRunRequest`
  - **Response `200 OK`**: `EvalRunDetail` (or `EvalRunSummary` if async; synchronous completion returns `EvalRunDetail`).
- **`GET /api/eval/runs`**
  - **Response `200 OK`**: `list[EvalRunSummary]` (most recent first).
- **`GET /api/eval/runs/{run_id}`**
  - **Response `200 OK`**: `EvalRunDetail`
  - **Response `404 Not Found`**: `{ "detail": "Eval run '<run_id>' not found" }`

---

## 3. POST SSE Event Protocol

Each frame emitted by `POST /api/query/stream` follows standard Server-Sent Events wire framing:

```text
event: <SseEventType>
data: <JSON object>

```

Frozen `SseEventType` values (9 total):

| Event Name | Emitted When | `data` Payload Shape |
|---|---|---|
| `schema_pruned` | Schema pruning finishes (or full schema selected for `naive`) | `SchemaPruningTrace` |
| `sql_generated` | LLM or rule engine produces candidate SQL for an attempt | `{ "attempt": number, "sql": string }` |
| `guard_checked` | SQL AST Guard inspects candidate SQL | `{ "attempt": number, "verdict": GuardVerdict }` |
| `correction_retry` | An attempt failed guard or SQLite execution and a retry is triggered | `CorrectionAttempt` |
| `query_executed` | Read-only SQL executed successfully against SQLite | `{ "attempt": number, "result": QueryResultData }` |
| `chart_ready` | Chart specification inferred from query result | `ChartSpec` |
| `answer_delta` | Natural-language insight text chunk streamed | `{ "delta": string }` |
| `done` | Final aggregated response ready; stream ends cleanly | `QueryResponse` |
| `error` | Unrecoverable error occurred; stream ends | `{ "message": string, "code"?: string }` |

Rules:
- Every stream MUST terminate with either `done` or `error`.
- Frontend MUST parse SSE frames from `fetch()` `ReadableStream` (`POST` body) — never `EventSource` (which only supports `GET` and cannot carry `byok_api_key` safely in the request body).

---

## 4. Phase 1 Four-Package File Ownership Boundaries

To guarantee **zero merge conflicts** during parallel Phase 1 execution, each package owns a strictly disjoint set of files.

### Read-Only Shared Frozen Contracts (DO NOT MODIFY in Phase 1)
- `.gitignore`
- `.python-version`
- `docs/api-contract.md`
- `backend/pyproject.toml`
- `backend/app/__init__.py`
- `backend/app/schemas.py`
- `backend/app/db/__init__.py`
- `backend/app/db/base.py`
- `backend/app/engine/__init__.py`
- `backend/app/engine/base.py`
- `backend/tests/test_contracts.py`
- `web/package.json`
- `web/tsconfig.json`
- `web/vite.config.ts`
- `web/index.html`
- `web/tailwind.config.js`
- `web/postcss.config.js`
- `web/src/types/api.ts`
- `web/src/main.tsx`

### Package Ownership Matrix

| Package | Scope | Exclusive Owned Files / Directories | Imports / Implements |
|---|---|---|---|
| **Package A** (Data & SQL AST Sandbox) | Deterministic 8-table SQLite generator, read-only SQLite executor, `sqlglot` AST Guard | `backend/app/db/seed.py`<br>`backend/app/db/database.py`<br>`backend/app/db/sql_guard.py`<br>`backend/tests/test_db_and_guard.py` | Implements `DatabaseProtocol` & `SqlGuardProtocol` from `backend/app/db/base.py`; uses `PRESET_TABLES` and models from `backend/app/schemas.py` |
| **Package B** (Schema Pruning, Self-Correction, Chart Inference & FastAPI App) | Schema pruner, OpenAI-compatible LLM client + deterministic mock fallback, Self-Correction engine, Chart recommender, FastAPI routes & rate limiter | `backend/app/config.py`<br>`backend/app/engine/pruner.py`<br>`backend/app/engine/llm_client.py`<br>`backend/app/engine/chart.py`<br>`backend/app/engine/pipeline.py`<br>`backend/app/api/` (e.g. `routes.py`, `rate_limit.py`)<br>`backend/app/main.py`<br>`backend/tests/test_engine_and_api.py` | Implements `TextToSqlEngineProtocol` from `backend/app/engine/base.py`; consumes `DatabaseProtocol` & `SqlGuardProtocol` via dependency injection |
| **Package C** (25-Case Eval Engine) | 25 benchmark cases across 5 categories, execution equivalence grader, multi-strategy Eval runner & in-memory/JSON run store | `backend/app/eval/__init__.py`<br>`backend/app/eval/cases.py`<br>`backend/app/eval/grader.py`<br>`backend/app/eval/runner.py`<br>`backend/tests/test_eval.py` | Consumes `TextToSqlEngineProtocol` and `DatabaseProtocol`; returns `EvalCase`, `EvalCaseResult`, `EvalStrategySummary`, `EvalRunSummary`, `EvalRunDetail` |
| **Package D** (React/TS/Tailwind 3-Tab Workbench Frontend) | ChatBI Ask Workbench (SSE trace + auto charts + SQL/table view), SQL Sandbox Playground, Eval Comparison Dashboard, Schema Explorer, BYOK settings modal | `web/src/App.tsx`<br>`web/src/index.css`<br>`web/src/api/`<br>`web/src/components/`<br>`web/src/pages/`<br>`web/src/hooks/`<br>`web/src/__tests__/` | Imports all DTOs & SSE types exclusively from `web/src/types/api.ts`; calls `/api/*` endpoints defined in Section 2 |

> **Integration Note**: In Phase 2 (Integration & Docker), `backend/app/main.py` mounts the Package C eval router and serves `web/dist/` static assets, plus adds `Dockerfile` and `render.yaml`.

---

## 5. Eight Preset Business Tables Schema Specification

Database dialect: **SQLite 3** (opened in read-only URI mode `file:<path>?mode=ro` for all query executions).
All table names are frozen in `PRESET_TABLES` (`backend/app/db/base.py` and `web/src/types/api.ts`).

### 5.1 `users` (SaaS + E-Commerce Customers)
| Column | SQLite Type | Constraints / Notes |
|---|---|---|
| `user_id` | `INTEGER` | `PRIMARY KEY` |
| `name` | `TEXT` | `NOT NULL` |
| `email` | `TEXT` | `NOT NULL UNIQUE` |
| `country` | `TEXT` | `NOT NULL` (e.g., `US`, `CN`, `UK`, `DE`, `JP`, `SG`) |
| `region` | `TEXT` | `NOT NULL` (`NA`, `APAC`, `EMEA`) |
| `segment` | `TEXT` | `NOT NULL` (`enterprise`, `smb`, `consumer`) |
| `acquisition_channel` | `TEXT` | `NOT NULL` (`organic`, `paid_search`, `social`, `referral`, `partner`) |
| `signup_date` | `TEXT` | `NOT NULL` ISO-8601 `YYYY-MM-DD` |
| `is_active` | `INTEGER` | `NOT NULL` (`0` or `1`) |

### 5.2 `categories` (Product Hierarchy)
| Column | SQLite Type | Constraints / Notes |
|---|---|---|
| `category_id` | `INTEGER` | `PRIMARY KEY` |
| `name` | `TEXT` | `NOT NULL UNIQUE` |
| `parent_category` | `TEXT` | `NULLABLE` |
| `margin_target_pct` | `REAL` | `NOT NULL` (e.g. `0.35`) |

### 5.3 `products` (Catalog)
| Column | SQLite Type | Constraints / Notes |
|---|---|---|
| `product_id` | `INTEGER` | `PRIMARY KEY` |
| `sku` | `TEXT` | `NOT NULL UNIQUE` |
| `name` | `TEXT` | `NOT NULL` |
| `category_id` | `INTEGER` | `NOT NULL`, `FOREIGN KEY REFERENCES categories(category_id)` |
| `unit_price` | `REAL` | `NOT NULL` |
| `unit_cost` | `REAL` | `NOT NULL` |
| `stock_qty` | `INTEGER` | `NOT NULL` |
| `is_active` | `INTEGER` | `NOT NULL` (`0` or `1`) |

### 5.4 `orders` (Order Headers)
| Column | SQLite Type | Constraints / Notes |
|---|---|---|
| `order_id` | `INTEGER` | `PRIMARY KEY` |
| `user_id` | `INTEGER` | `NOT NULL`, `FOREIGN KEY REFERENCES users(user_id)` |
| `campaign_id` | `INTEGER` | `NULLABLE`, `FOREIGN KEY REFERENCES marketing_campaigns(campaign_id)` |
| `order_date` | `TEXT` | `NOT NULL` ISO-8601 `YYYY-MM-DD` |
| `status` | `TEXT` | `NOT NULL` (`completed`, `pending`, `cancelled`, `refunded`) |
| `payment_method` | `TEXT` | `NOT NULL` (`credit_card`, `bank_transfer`, `wallet`, `invoice`) |
| `subtotal_amount` | `REAL` | `NOT NULL` |
| `discount_amount` | `REAL` | `NOT NULL DEFAULT 0.0` |
| `total_amount` | `REAL` | `NOT NULL` |

### 5.5 `order_items` (Order Line Items)
| Column | SQLite Type | Constraints / Notes |
|---|---|---|
| `item_id` | `INTEGER` | `PRIMARY KEY` |
| `order_id` | `INTEGER` | `NOT NULL`, `FOREIGN KEY REFERENCES orders(order_id)` |
| `product_id` | `INTEGER` | `NOT NULL`, `FOREIGN KEY REFERENCES products(product_id)` |
| `quantity` | `INTEGER` | `NOT NULL` |
| `unit_price` | `REAL` | `NOT NULL` |
| `line_total` | `REAL` | `NOT NULL` |

### 5.6 `subscriptions` (Recurring SaaS Plans)
| Column | SQLite Type | Constraints / Notes |
|---|---|---|
| `subscription_id` | `INTEGER` | `PRIMARY KEY` |
| `user_id` | `INTEGER` | `NOT NULL`, `FOREIGN KEY REFERENCES users(user_id)` |
| `plan_tier` | `TEXT` | `NOT NULL` (`free`, `starter`, `pro`, `enterprise`) |
| `billing_cycle` | `TEXT` | `NOT NULL` (`monthly`, `annual`) |
| `mrr_amount` | `REAL` | `NOT NULL` |
| `start_date` | `TEXT` | `NOT NULL` ISO-8601 `YYYY-MM-DD` |
| `end_date` | `TEXT` | `NULLABLE` ISO-8601 `YYYY-MM-DD` |
| `status` | `TEXT` | `NOT NULL` (`active`, `churned`, `paused`, `trial`) |

### 5.7 `support_tickets` (Customer Support SLA)
| Column | SQLite Type | Constraints / Notes |
|---|---|---|
| `ticket_id` | `INTEGER` | `PRIMARY KEY` |
| `user_id` | `INTEGER` | `NOT NULL`, `FOREIGN KEY REFERENCES users(user_id)` |
| `order_id` | `INTEGER` | `NULLABLE`, `FOREIGN KEY REFERENCES orders(order_id)` |
| `category` | `TEXT` | `NOT NULL` (`billing`, `technical`, `shipping`, `refund`, `account`) |
| `priority` | `TEXT` | `NOT NULL` (`low`, `medium`, `high`, `urgent`) |
| `status` | `TEXT` | `NOT NULL` (`open`, `in_progress`, `resolved`, `closed`) |
| `created_at` | `TEXT` | `NOT NULL` ISO-8601 `YYYY-MM-DD HH:MM:SS` |
| `resolved_at` | `TEXT` | `NULLABLE` ISO-8601 `YYYY-MM-DD HH:MM:SS` |
| `resolution_hours` | `REAL` | `NULLABLE` |
| `csat_score` | `INTEGER` | `NULLABLE` (`1`..`5`) |

### 5.8 `marketing_campaigns` (Campaign Spend & Attribution)
| Column | SQLite Type | Constraints / Notes |
|---|---|---|
| `campaign_id` | `INTEGER` | `PRIMARY KEY` |
| `name` | `TEXT` | `NOT NULL` |
| `channel` | `TEXT` | `NOT NULL` (`paid_search`, `social`, `email`, `affiliate`, `display`) |
| `start_date` | `TEXT` | `NOT NULL` ISO-8601 `YYYY-MM-DD` |
| `end_date` | `TEXT` | `NOT NULL` ISO-8601 `YYYY-MM-DD` |
| `budget` | `REAL` | `NOT NULL` |
| `spend` | `REAL` | `NOT NULL` |
| `impressions` | `INTEGER` | `NOT NULL` |
| `clicks` | `INTEGER` | `NOT NULL` |

### Data Volume & Determinism Guidelines (for Package A)
- Seed generator MUST use a fixed RNG seed (e.g. `random.Random(42)`) so every build produces identical data and Eval reference SQL produces deterministic results.
- Recommended row counts: `categories` ~10, `products` ~60, `marketing_campaigns` ~20, `users` ~500, `orders` ~2,500, `order_items` ~6,000, `subscriptions` ~400, `support_tickets` ~600 (~10,000 total rows, < 3 MB SQLite file).
- Date range: `2024-01-01` to `2025-12-31` (24 full months for rich YoY/MoM time-series and window-function queries).
