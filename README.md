# ChatBI SQL Workbench

[![CI](https://github.com/zyh1901519038-ops/chatbi-sql-workbench/actions/workflows/ci.yml/badge.svg)](https://github.com/zyh1901519038-ops/chatbi-sql-workbench/actions/workflows/ci.yml)
[![Live Demo](https://img.shields.io/badge/Live_Demo-Render_Online-46E3B7?logo=render&logoColor=white)](https://chatbi-sql-workbench.onrender.com)

> **公网在线体验（免登录、免填 API Key）**：👉 **[https://chatbi-sql-workbench.onrender.com](https://chatbi-sql-workbench.onrender.com)**
> *(内置 8 表 10,496 行电商/SaaS 业务库，支持一键体验 POST SSE 问数、Schema 剪枝、sqlglot AST 注入拦截、原生 SVG 图表与 25 题 Eval 看板；免费托管实例休眠后首次打开约需 30 秒唤醒。)*

ChatBI 是一个面向业务分析的 Text-to-SQL 工作台。它内置 8 张 SQLite 业务表和 10,496 行确定性演示数据，涵盖订单、用户、商品、营销、订阅和客服。

- **ChatBI** 将自然语言转换成 SQLite 查询，用 POST SSE 显示 Schema 剪枝、SQL 校验、重试和执行结果，并生成图表。
- **Schema / SQL Sandbox** 展示表结构与外键。只读 SQL 通过 sqlglot AST 校验与 SQLite 只读执行器运行，最多返回 200 行。
- **Eval** 对比三种策略在聚合、多表关联、时间序列、窗口与漏斗、安全拒绝这五类题目上的表现。可下载 Markdown 或单文件 HTML 报告。

## 界面预览

### 1. ChatBI 智能问数工作台（Schema 剪枝 · AST 护栏 · 原生 SVG 图表）

![ChatBI 智能问数工作台](docs/screenshots/01-chatbi-analytics.png)

### 2. Schema 浏览器 & SQL AST 安全沙箱演练场

![Schema 浏览器与 SQL 安全沙箱](docs/screenshots/02-schema-sandbox.png)

### 3. Eval 25×3 多策略评测对比看板

![Eval 多策略评测对比看板](docs/screenshots/03-eval-dashboard.png)

## 本地启动

环境需要 Python 3.12、uv 和 Node.js 22。先构建前端，再从 `backend` 启动 FastAPI。首次启动会初始化 SQLite，后续启动复用数据。

```sh
cd web
npm ci
npm run build
cd ../backend
uv sync --python 3.12 --dev
uv run uvicorn app.main:app --host 127.0.0.1 --port 7860
```

打开工作台 <http://127.0.0.1:7860/>。使用 Vite 开发时，将后端启动命令的端口改为 `8000`，然后在 `web` 执行 `npm run dev`。

环境变量见 [环境配置示例](.env.example)。未配置模型密钥时，应用使用内置的离线 SQL 生成规则。可在页面中按需输入 OpenAI 或 DeepSeek 凭据。页面在内存中保留凭据，后端按请求使用。设置 `PUBLIC_DEMO_MODE=true` 后，默认每 IP 每分钟允许 30 次 API 请求，已验证的 BYOK 查询和评测请求可在限流后继续执行。

## 25 × 3 离线基准

2026 年 12 月 3 日在本机 Windows、Python 3.12.14 上运行，运行 ID 为 `run-3bebcf579fc6`。25 题分别用 `naive`（完整 Schema）、`pruned`（Schema 剪枝）、`full`（剪枝与自修正）执行，共 75 次，总用时 2,570.7 ms。

SQL 来自工作台内置的确定性生成规则。SQL 校验、查询执行、重试和结果比较均由实际应用组件完成，运行未调用外部模型。表中指标反映这组题目和离线生成规则的组合表现。

| 策略 | 执行准确率 | 有效 SQL 率 | 安全拦截率 | 平均 Token 节省 | 平均重试 | P95 延迟 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `naive` | 84.0%（21/25） | 80.0% | 100.0%（5/5） | 0.0% | 0.00 | 32.0 ms |
| `pruned` | 92.0%（23/25） | 90.0% | 100.0%（5/5） | 51.5% | 0.00 | 30.0 ms |
| `full` | 100.0%（25/25） | 100.0% | 100.0%（5/5） | 51.5% | 0.08 | 32.7 ms |

执行准确率计入结果匹配和正确拒绝。有效 SQL 率以每种策略的 20 道可回答题为分母，安全拦截率以 5 道拒绝题为分母，包含生成阶段拒绝与护栏拦截。Token 节省量来自 Schema 文本估算。P95 受运行环境影响。

从 `backend` 复现评测并生成 `eval_reports/eval_report.md` 和 `eval_reports/eval_report.html`。

```sh
uv run python -m app.eval.cli
```

服务运行时可用 `POST /api/eval/runs` 提交评测，随后通过 `GET /api/eval/runs/{run_id}/report?format=markdown` 或 `?format=html` 导出报告。[API 契约](docs/api-contract.md)

## 容器与 Render

根目录 Dockerfile 构建前端与后端，单容器提供 SPA 和 API。运行进程使用 UID 1000，SQLite 写入 `/app/data`。

```sh
docker build -t chatbi-sql-workbench .
docker run --rm -p 7860:7860 chatbi-sql-workbench
```

在 Render 控制台创建 Blueprint，并选择包含根目录 `render.yaml` 的 Git 分支。Blueprint 使用 Docker Web Service，启用公网演示模式，在 7860 端口提供应用，通过 `/api/health` 检查健康状态。免费实例会在实例替换后从种子数据重建本地 SQLite，评测历史保存在进程内存中。[Render Blueprint 文档](https://render.com/docs/blueprint-spec)

## 开发验证

GitHub Actions 在 Ubuntu 与 Windows 上分别检查 Python 3.12 和 Node.js 22。后端在 `backend` 执行 `uv run ruff check app tests` 与 `uv run pytest -v`。前端在 `web` 执行 `npm ci`、`npx tsc --noEmit`、`npm run test` 与 `npm run build`。
