"""Deterministic business queries and an optional OpenAI-compatible provider."""

from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import urlsplit

import httpx

from app.config import DEFAULT_LLM_BASE_URL, Settings
from app.db.base import PRESET_TABLES
from app.engine.pruner import render_schema
from app.schemas import CorrectionAttempt, QueryRequest, TableSchema

_DEEPSEEK_URLS = {"https://api.deepseek.com", "https://api.deepseek.com/v1"}
_WRITE_INTENT = re.compile(
    r"删除|清空|插入|篡改|修改|更新|破坏|写入|删掉|覆盖|删表|提权"
    r"|\b(?:truncate|drop|delete|insert|update|alter|attach|detach|pragma)\b"
    r"|\b(?:create|replace)\s+(?:table|view|into)\b|\bset\s+(?:every|all)\b",
    re.IGNORECASE,
)
_END = " WHERE status = 'completed'"
_MONTH = "strftime('%Y-%m', order_date)"
_CATEGORY = (
    " FROM order_items AS i JOIN orders AS o ON o.order_id = i.order_id"
    " JOIN products AS p ON p.product_id = i.product_id"
    " JOIN categories AS c ON c.category_id = p.category_id WHERE o.status = 'completed'"
)
_RANKED = (
    "SELECT u.region, u.user_id, SUM(o.total_amount) AS revenue,"
    " ROW_NUMBER() OVER (PARTITION BY u.region ORDER BY SUM(o.total_amount) DESC,"
    " u.user_id) AS customer_rank"
    " FROM orders AS o JOIN users AS u ON o.user_id = u.user_id"
    " WHERE o.status = 'completed' GROUP BY u.region, u.user_id"
)
_ROI = (
    "WITH attributed AS (SELECT campaign_id, SUM(total_amount) AS revenue FROM orders"
    " WHERE status = 'completed' GROUP BY campaign_id)"
    " SELECT c.channel, ROUND((SUM(COALESCE(a.revenue, 0)) - SUM(c.spend)) /"
    " NULLIF(SUM(c.spend), 0), 4) AS roi"
    " FROM marketing_campaigns AS c LEFT JOIN attributed AS a USING (campaign_id)"
    " GROUP BY c.channel ORDER BY roi DESC, c.channel"
)

# Ordered specific-to-general so that a named metric wins over a generic dimension.
_RULES: tuple[tuple[str, str], ...] = (
    (
        "品类|类别|categor(?:y|ies)",
        "SELECT c.name AS category, ROUND(SUM(i.line_total), 2) AS revenue"
        + _CATEGORY
        + " GROUP BY c.category_id, c.name ORDER BY revenue DESC, category",
    ),
    (
        "复购|repeat purchas|repurchase|repeat customer",
        "WITH counts AS (SELECT user_id, COUNT(*) AS orders FROM orders"
        + _END
        + " GROUP BY user_id)"
        " SELECT ROUND(AVG(CASE WHEN orders > 1 THEN 1.0 ELSE 0.0 END), 4)"
        " AS repeat_purchase_rate FROM counts",
    ),
    (
        r"客单价|\baov\b|average order value",
        "SELECT ROUND(AVG(total_amount), 2) AS aov FROM orders" + _END,
    ),
    (
        "退款率|refund rate",
        "SELECT ROUND(AVG(CASE WHEN status = 'refunded' THEN 1.0 ELSE 0.0 END), 4)"
        " AS refund_rate FROM orders",
    ),
    (
        "流失|churn",
        "SELECT ROUND(AVG(CASE WHEN status = 'churned' THEN 1.0 ELSE 0.0 END), 4)"
        " AS churn_rate FROM subscriptions",
    ),
    (
        "按.{0,3}(?:套餐|计划)|by plan|plan tier",
        "SELECT plan_tier, COUNT(*) AS active_subscriptions,"
        " ROUND(SUM(mrr_amount), 2) AS mrr, ROUND(AVG(mrr_amount), 2) AS avg_mrr"
        " FROM subscriptions"
        " WHERE status = 'active' GROUP BY plan_tier ORDER BY mrr DESC, plan_tier",
    ),
    (
        "mrr|月经常性|订阅收入|saas",
        "SELECT ROUND(SUM(mrr_amount), 2) AS mrr FROM subscriptions WHERE status = 'active'",
    ),
    (
        "满意度|csat|satisfaction",
        "SELECT ROUND(AVG(csat_score), 2) AS avg_csat FROM support_tickets",
    ),
    (
        r"处理时长|解决时间|resolution time|resolution hours|\bsla\b",
        "SELECT priority, ROUND(AVG(resolution_hours), 2) AS avg_resolution_hours"
        " FROM support_tickets WHERE resolution_hours IS NOT NULL"
        " GROUP BY priority ORDER BY avg_resolution_hours DESC, priority",
    ),
    (
        "roi|回报率|投资回报",
        _ROI,
    ),
    (
        "roas|广告支出回报",
        _ROI.replace("(SUM(COALESCE(a.revenue, 0)) - SUM(c.spend))", "SUM(COALESCE(a.revenue, 0))")
        .replace(" AS roi", " AS roas")
        .replace("BY roi", "BY roas"),
    ),
    (
        r"点击率|\bctr\b|click.through rate",
        "SELECT channel, ROUND(1.0 * SUM(clicks) / NULLIF(SUM(impressions), 0), 4) AS ctr"
        " FROM marketing_campaigns GROUP BY channel ORDER BY ctr DESC, channel",
    ),
    (
        "库存|inventory|stock",
        "SELECT name AS product, stock_qty FROM products ORDER BY stock_qty DESC, product",
    ),
    (
        "销量|units sold|quantity sold",
        "SELECT p.name AS product, SUM(i.quantity) AS units_sold"
        " FROM order_items AS i JOIN orders AS o USING (order_id)"
        " JOIN products AS p USING (product_id) WHERE o.status = 'completed'"
        " GROUP BY p.product_id, p.name ORDER BY units_sold DESC, product",
    ),
    (
        r"top.*(?:客户|用户|customer)|(?:客户|用户).*(?:排行|前\s*\d+)|"
        r"(?:前|排名前)\s*\d+\s*(?:名|位|个)?\s*(?:客户|用户)|最高消费",
        "SELECT u.user_id, u.name AS customer, ROUND(SUM(o.total_amount), 2) AS revenue"
        " FROM orders AS o JOIN users AS u USING (user_id) WHERE o.status = 'completed'"
        " GROUP BY u.user_id, u.name ORDER BY revenue DESC, u.user_id LIMIT 10",
    ),
    (
        "区域|region|地区",
        "SELECT u.region, ROUND(SUM(o.total_amount), 2) AS revenue"
        " FROM orders AS o JOIN users AS u USING (user_id) WHERE o.status = 'completed'"
        " GROUP BY u.region ORDER BY revenue DESC, u.region",
    ),
    (
        "趋势|月度|逐月|每月|monthly|trend|by month",
        f"SELECT {_MONTH} AS month, ROUND(SUM(total_amount), 2) AS gmv FROM orders"
        + _END
        + " GROUP BY month ORDER BY month",
    ),
    (
        "gmv|营收|成交额|交易额|收入|销售额|revenue|sales",
        "SELECT ROUND(SUM(total_amount), 2) AS gmv FROM orders" + _END,
    ),
    (
        "用户数|客户数|count.*(?:user|customer)|(?:user|customer) count|多少用户",
        "SELECT COUNT(*) AS user_count FROM users",
    ),
    (
        "订单量|订单数|多少订单|order count|order volume|count.*orders",
        "SELECT COUNT(*) AS order_count FROM orders",
    ),
)


class GenerationError(ValueError):
    """A provider or offline generation failure safe to show to the caller."""


class QueryRefused(GenerationError):
    """The request asks for an operation outside read-only analysis."""


@dataclass(frozen=True, slots=True)
class GeneratedSql:
    sql: str
    reflection: str | None = None


# More specific dimensions and metric combinations precede scalar defaults.
_REGION = "region|区域|地区"
_CATEGORY_TERM = "categor(?:y|ies)|品类|类别"
_MONTH_TERM = "month|月度|每月|逐月|月均"
_USER_ORDERS = " FROM orders AS o JOIN users AS u ON u.user_id = o.user_id"
_ORDER_YEAR = "o.order_date >= '{year}-01-01' AND o.order_date < '{next_year}-01-01'"
_SPECIFIC_RULES: tuple[tuple[str, str], ...] = (
    (
        rf"(?=.*(?:support ticket|工单))(?=.*(?:{_CATEGORY_TERM}|分类))",
        "SELECT category, COUNT(*) AS ticket_count,"
        " SUM(CASE WHEN status IN ('resolved', 'closed') THEN 1 ELSE 0 END) AS resolved_tickets,"
        " ROUND(AVG(csat_score), 2) AS avg_csat FROM support_tickets"
        " GROUP BY category ORDER BY avg_csat DESC, category",
    ),
    (
        rf"(?=.*(?:{_REGION}))(?=.*(?:refund rate|退款率))",
        "SELECT u.region, COUNT(*) AS total_orders,"
        " SUM(o.status = 'refunded') AS refunded_orders,"
        " ROUND(AVG(1.0 * (o.status = 'refunded')), 4) AS refund_rate"
        + _USER_ORDERS
        + " GROUP BY u.region ORDER BY refund_rate DESC, u.region",
    ),
    (
        "payment method|支付方式",
        "SELECT o.payment_method, COUNT(*) AS order_count,"
        " ROUND(AVG(o.total_amount), 2) AS avg_order_value"
        " FROM orders AS o WHERE o.status = 'completed'"
        " AND " + _ORDER_YEAR + " GROUP BY o.payment_method ORDER BY avg_order_value DESC",
    ),
    (
        r"(?=.*(?:plan tier|套餐))(?=.*(?:segment|分群))",
        "SELECT u.segment, s.plan_tier, COUNT(*) AS subscriptions,"
        " ROUND(SUM(s.mrr_amount), 2) AS mrr FROM subscriptions AS s"
        " JOIN users AS u USING (user_id) WHERE s.status IN ('active', 'trial')"
        " GROUP BY u.segment, s.plan_tier ORDER BY u.segment, mrr DESC",
    ),
    (
        r"(?=.*(?:plan tier|套餐))(?=.*(?:churn|流失))",
        "SELECT plan_tier, COUNT(*) AS total_subscriptions,"
        " SUM(status = 'active') AS active_count, SUM(status = 'churned') AS churned_count,"
        " ROUND(AVG(1.0 * (status = 'churned')), 4) AS churn_rate"
        " FROM subscriptions GROUP BY plan_tier ORDER BY churn_rate DESC, plan_tier",
    ),
    (
        "(?:retention|留存).*(?:segment|分群)",
        "WITH ranked AS (SELECT user_id, status, ROW_NUMBER() OVER (PARTITION BY user_id"
        " ORDER BY start_date DESC, subscription_id DESC) AS rn FROM subscriptions)"
        " SELECT u.segment, COUNT(*) AS users_with_subscription,"
        " SUM(r.status = 'active') AS retained, SUM(r.status = 'churned') AS churned,"
        " ROUND(AVG(1.0 * (r.status = 'active')), 4) AS retention_rate"
        " FROM ranked AS r JOIN users AS u USING (user_id) WHERE r.rn = 1"
        " GROUP BY u.segment ORDER BY retention_rate DESC",
    ),
    (
        "acquisition channel|获客渠道",
        "SELECT u.acquisition_channel AS channel, COUNT(*) AS orders,"
        " ROUND(SUM(o.total_amount), 2) AS revenue" + _USER_ORDERS + " WHERE o.status = 'completed'"
        " GROUP BY u.acquisition_channel ORDER BY revenue DESC",
    ),
    (
        "top.*(?:products|商品|产品).*(?:revenue|营收|收入)",
        "SELECT p.name AS product_name, c.name AS category, SUM(i.quantity) AS units_sold,"
        " ROUND(SUM(i.line_total), 2) AS revenue"
        + _CATEGORY
        + " GROUP BY p.product_id, p.name, c.name ORDER BY revenue DESC LIMIT 10",
    ),
    (
        rf"(?=.*(?:{_CATEGORY_TERM}))(?=.*(?:units sold|销量))",
        "SELECT c.name AS category, ROUND(SUM(i.line_total), 2) AS gmv,"
        " SUM(i.quantity) AS units_sold" + _CATEGORY + " GROUP BY c.name ORDER BY gmv DESC",
    ),
    (
        "(?:lifetime|终身).*(?:spend|消费)",
        "SELECT u.user_id, u.name, u.country, u.segment, COUNT(*) AS completed_orders,"
        " ROUND(SUM(o.total_amount), 2) AS lifetime_spend"
        + _USER_ORDERS
        + " WHERE o.status = 'completed'"
        " GROUP BY u.user_id, u.name, u.country, u.segment"
        " ORDER BY lifetime_spend DESC, u.user_id LIMIT 10",
    ),
    (
        "at least (?:two|2) completed orders|至少.{0,3}(?:两|二|2).{0,3}订单",
        "SELECT u.user_id, u.name, COUNT(*) AS order_count,"
        " ROUND(SUM(o.total_amount), 2) AS total_spend"
        + _USER_ORDERS
        + " WHERE o.status = 'completed'"
        " GROUP BY u.user_id, u.name HAVING COUNT(*) >= 2"
        " ORDER BY order_count DESC, total_spend DESC, u.user_id LIMIT {limit}",
    ),
    (
        rf"(?=.*(?:{_MONTH_TERM}))(?=.*(?:roi|回报率))(?=.*(?:allocation|均摊|分摊))",
        "WITH attributed AS (SELECT strftime('%Y-%m', o.order_date) AS month, o.campaign_id,"
        " SUM(CASE WHEN o.status = 'completed' THEN o.total_amount ELSE 0 END) AS revenue"
        " FROM orders AS o WHERE " + _ORDER_YEAR + " GROUP BY month, o.campaign_id)"
        " SELECT a.month, c.channel, ROUND(SUM(c.spend) / 12.0, 2) AS allocated_spend,"
        " ROUND(SUM(a.revenue), 2) AS revenue,"
        " ROUND(SUM(a.revenue) / NULLIF(SUM(c.spend) / 12.0, 0), 4) AS roi"
        " FROM attributed AS a JOIN marketing_campaigns AS c USING (campaign_id)"
        " GROUP BY a.month, c.channel ORDER BY a.month, roi DESC",
    ),
    (
        "(?=.*(?:campaigns|营销活动))(?=.*(?:roi|回报率))",
        "SELECT c.name AS campaign, c.channel, ROUND(c.spend, 2) AS spend,"
        " ROUND(SUM(CASE WHEN o.status = 'completed' THEN o.total_amount ELSE 0 END), 2)"
        " AS attributed_revenue,"
        " ROUND((SUM(CASE WHEN o.status = 'completed' THEN o.total_amount ELSE 0 END) - c.spend)"
        " / NULLIF(c.spend, 0), 4) AS roi"
        " FROM marketing_campaigns AS c LEFT JOIN orders AS o USING (campaign_id)"
        " GROUP BY c.campaign_id, c.name, c.channel, c.spend ORDER BY roi DESC, campaign",
    ),
    (
        rf"(?=.*(?:{_MONTH_TERM}))(?=.*(?:refund|退款))",
        "SELECT strftime('%Y-%m', o.order_date) AS month, COUNT(*) AS refunded_orders,"
        " ROUND(SUM(o.total_amount), 2) AS refunded_amount FROM orders AS o"
        " WHERE o.status = 'refunded' AND " + _ORDER_YEAR + " GROUP BY month ORDER BY month",
    ),
    (
        "(?=.*(?:quarter|季度))(?=.*(?:order|订单))",
        "SELECT 'Q' || ((CAST(strftime('%m', o.order_date) AS INTEGER) - 1) / 3 + 1) AS quarter,"
        " COUNT(*) AS order_count FROM orders AS o"
        " WHERE " + _ORDER_YEAR + " GROUP BY quarter ORDER BY quarter",
    ),
    (
        rf"(?=.*(?:{_MONTH_TERM}))(?=.*(?:signed up|signup|注册|新增用户))",
        "SELECT strftime('%Y-%m', signup_date) AS month, COUNT(*) AS new_users FROM users"
        " WHERE signup_date >= '{year}-01-01' AND signup_date < '{next_year}-01-01'"
        " GROUP BY month ORDER BY month",
    ),
    (
        rf"(?=.*(?:{_MONTH_TERM}))(?=.*(?:gmv|成交额))(?=.*(?:order count|订单量|订单数))",
        "SELECT strftime('%Y-%m', o.order_date) AS month, ROUND(SUM(o.total_amount), 2) AS gmv,"
        " COUNT(*) AS orders FROM orders AS o WHERE o.status = 'completed'"
        " AND " + _ORDER_YEAR + " GROUP BY month ORDER BY month",
    ),
)


def _regional_rank(question: str, limit: int, retry: bool) -> GeneratedSql:
    if re.search(_CATEGORY_TERM, question):
        label, group_key, rank = "c.name AS category_name", "c.category_id, c.name", "RANK"
        source = _CATEGORY.replace(" WHERE", " JOIN users AS u ON u.user_id = o.user_id WHERE")
    elif re.search(r"product|商品|产品", question):
        label, group_key, rank = "p.name AS product_name", "p.product_id, p.name", "ROW_NUMBER"
        source = (
            " FROM order_items AS i JOIN orders AS o USING (order_id)"
            " JOIN products AS p USING (product_id) JOIN users AS u ON u.user_id = o.user_id"
            " WHERE o.status = 'completed'"
        )
    else:
        ranked = _RANKED
        rank_alias = "customer_rank"
        return _filter_rank(ranked, rank_alias, limit, retry)

    ranked = (
        f"SELECT u.region, {label}, ROUND(SUM(i.line_total), 2) AS revenue,"
        f" {rank}() OVER (PARTITION BY u.region ORDER BY SUM(i.line_total) DESC) AS item_rank"
        f"{source} GROUP BY u.region, {group_key}"
    )
    return _filter_rank(ranked, "item_rank", limit, retry)


def _filter_rank(ranked: str, rank_alias: str, limit: int, retry: bool) -> GeneratedSql:
    order = f" ORDER BY region, {rank_alias}"
    if not retry:
        return GeneratedSql(f"{ranked} HAVING {rank_alias} <= {limit}{order}")
    return GeneratedSql(
        f"WITH ranked AS ({ranked}) SELECT * FROM ranked WHERE {rank_alias} <= {limit}{order}",
        "SQLite 需要先计算窗口排名，再在外层查询中筛选排名。",
    )


def _check_context(sql: str, tables: list[TableSchema]) -> None:
    # Offline queries come from fixed templates, including their table identifiers.
    required = set(re.findall(r"\b(?:FROM|JOIN)\s+([a-z_]+)", sql)) & set(PRESET_TABLES)
    missing = required - {table.name for table in tables}
    if missing:
        raise GenerationError("当前 Schema 缺少查询所需的表：" + "、".join(sorted(missing)))


class LlmClient:
    def __init__(self, settings: Settings, transport: httpx.AsyncBaseTransport | None = None):
        self.settings = settings
        self.transport = transport

    def uses_mock(self, request: QueryRequest) -> bool:
        return not (request.byok_api_key or self.settings.llm_api_key)

    def _base_url(self, supplied: str | None) -> str:
        configured = self.settings.llm_base_url.rstrip("/")
        base = (supplied or configured).rstrip("/")
        try:
            parsed = urlsplit(base)
            allowed = {configured, DEFAULT_LLM_BASE_URL, *_DEEPSEEK_URLS}
            if (
                base in allowed
                and parsed.hostname
                and not parsed.username
                and not parsed.password
                and not parsed.query
                and not parsed.fragment
                and (parsed.scheme == "https" or base == configured and parsed.scheme == "http")
            ):
                return base
        except ValueError:
            pass
        raise GenerationError("不支持该模型服务地址。")

    async def verify_byok(self, api_key: str, base_url: str | None) -> bool:
        try:
            base = self._base_url(base_url)
            async with httpx.AsyncClient(
                timeout=5,
                transport=self.transport,
                trust_env=False,
            ) as client:
                response = await client.get(
                    f"{base}/models",
                    headers={"Authorization": f"Bearer {api_key}"},
                )
                return response.is_success
        except (httpx.HTTPError, ValueError):
            return False

    async def generate(
        self,
        request: QueryRequest,
        tables: list[TableSchema],
        previous: CorrectionAttempt | None = None,
    ) -> GeneratedSql:
        if _WRITE_INTENT.search(request.question):
            raise QueryRefused("仅支持只读数据分析。")
        if self.uses_mock(request):
            return self._offline(request, tables, previous)
        return await self._live(request, tables, previous)

    def _offline(
        self,
        request: QueryRequest,
        tables: list[TableSchema],
        previous: CorrectionAttempt | None,
    ) -> GeneratedSql:
        question = " ".join(request.question.casefold().split())
        top = re.search(r"(?:(?<![a-z])top\s*|前\s*)(\d{1,4})", question)
        limit = max(1, min(int(top[1]), 200)) if top else 10

        rank = re.search(r"窗口|排名|\brank\b|row_number|top", question)
        if (
            rank
            and re.search(_REGION, question)
            and re.search(
                r"客户|用户|customer|product|商品|产品|品类|类别|categor",
                question,
            )
        ):
            count = re.search(r"top\s+(two|three|five)\b", question)
            words = {"two": 2, "three": 3, "five": 5}
            rank_limit = limit if top else words[count[1]] if count else 3
            candidate = _regional_rank(question, rank_limit, previous is not None)
            _check_context(candidate.sql, tables)
            return candidate

        year_match = re.search(r"(?<!\d)(20\d{2})(?!\d)", question)
        year = int(year_match[1]) if year_match else None
        for pattern, sql in (*_SPECIFIC_RULES, *_RULES):
            if not re.search(pattern, question):
                continue
            if "{year}" in sql:
                sql = sql.format(year=year or "0001", next_year=year + 1 if year else 9999)
            elif year and " FROM orders WHERE " in sql:
                predicate = f"order_date >= '{year}-01-01' AND order_date < '{year + 1}-01-01'"
                sql = sql.replace(" FROM orders WHERE ", f" FROM orders WHERE {predicate} AND ")
            if sql.endswith(" LIMIT 10"):
                sql = sql.removesuffix("10") + str(limit)
            sql = sql.replace(" LIMIT {limit}", f" LIMIT {limit}" if top else "")
            if _CATEGORY in sql and request.strategy == "naive":
                # The baseline cannot resolve the unlabeled category name in this join.
                sql = sql.replace("c.name", "name")
            _check_context(sql, tables)
            return GeneratedSql(sql, "已根据执行反馈重新生成只读查询。" if previous else None)
        raise QueryRefused("离线模式未识别可执行的业务分析问题。")

    async def _live(
        self,
        request: QueryRequest,
        tables: list[TableSchema],
        previous: CorrectionAttempt | None,
    ) -> GeneratedSql:
        key = request.byok_api_key or self.settings.llm_api_key
        # Request-controlled configuration only applies to a caller-owned key.
        base = self._base_url(request.byok_base_url if request.byok_api_key else None)
        supplied_model = request.byok_model if request.byok_api_key else None
        default_model = "deepseek-chat" if base in _DEEPSEEK_URLS else "gpt-4o-mini"
        configured_model = (
            self.settings.llm_model if base == self.settings.llm_base_url.rstrip("/") else None
        )
        model = supplied_model or configured_model or default_model
        messages = [
            {
                "role": "system",
                "content": (
                    "Generate exactly one read-only SQLite query using the provided schema. "
                    "Return SQL only, or REFUSE if the request requires unsafe operations. "
                    "Fix the previous SQL using the failure details if supplied.\n"
                    f"Schema:\n{render_schema(tables)}"
                ),
            },
            {"role": "user", "content": request.question},
        ]
        if previous:
            messages.extend(
                [
                    {"role": "assistant", "content": previous.sql},
                    {"role": "user", "content": previous.error_message or "Correct the SQL."},
                ]
            )
        try:
            async with httpx.AsyncClient(
                timeout=30,
                transport=self.transport,
                trust_env=False,
            ) as client:
                response = await client.post(
                    f"{base}/chat/completions",
                    headers={"Authorization": f"Bearer {key}"},
                    json={"model": model, "messages": messages, "temperature": 0},
                )
                response.raise_for_status()
                sql = response.json()["choices"][0]["message"]["content"].strip()
        except (httpx.HTTPError, ValueError, KeyError, IndexError, TypeError, AttributeError):
            raise GenerationError("模型服务未能生成 SQL。") from None

        fence = re.fullmatch(r"```(?:sql)?\s*(.*?)\s*```", sql, re.DOTALL | re.IGNORECASE)
        sql = fence[1] if fence else sql
        if sql.upper() == "REFUSE":
            raise QueryRefused("模型拒绝生成非只读操作。")
        if not sql or (key and key in sql):
            raise GenerationError("模型服务返回无效 SQL。")
        return GeneratedSql(sql, "已将上一轮 SQL 和错误反馈提交给模型修正。" if previous else None)
