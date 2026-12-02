"""Rank schema tables against bilingual business terms and column metadata."""

import math
import re
from collections import Counter
from itertools import combinations

from app.schemas import DatabaseSchemaResponse, SchemaPruningTrace, TableSchema

TABLE_TERMS = {
    "users": "users user customer customers segment region signup signed cohort "
    "acquisition 用户 客户 区域 地区 注册 分群",
    "categories": "category categories category ranking 品类 类别 分类",
    "products": "product products sku inventory stock margin 商品 产品 库存 毛利 品类",
    "orders": "order orders revenue gmv aov refund refunded purchase repurchase sales spend "
    "attributed roi roas customer customers 趋势 月度 每月 逐月 回报率 "
    "订单 成交 营收 收入 销售额 复购 客单价 退款 区域 地区 客户",
    "order_items": "items quantity line sales units category categories product products "
    "明细 销量 品类 商品销售 毛利",
    "subscriptions": "saas subscription subscriptions mrr arr churn retention plan "
    "订阅 流失 续费 月经常性 套餐 留存",
    "support_tickets": "csat satisfaction support tickets sla resolution 工单 满意度 客服 响应",
    "marketing_campaigns": "marketing campaigns campaign channel roi roas ctr spend attributed "
    "营销 渠道 广告 投放 花费 回报率 点击率",
}

_WORD = re.compile(r"[a-z0-9]+")
_SCHEMA_TOKEN = re.compile(r"[A-Za-z_][A-Za-z_0-9]*|[0-9]+|[^\s]")


def _terms(text: str) -> list[str]:
    return _WORD.findall(text.casefold()) + [term for term in CHINESE_TERMS if term in text]


CHINESE_TERMS = sorted(
    {word for terms in TABLE_TERMS.values() for word in terms.split() if not word.isascii()}
)


def render_schema(tables: list[TableSchema]) -> str:
    """Serialize the exact schema context supplied to the generator."""
    blocks = []
    for table in tables:
        columns = ", ".join(f"{col.name} {col.data_type}" for col in table.columns)
        definition = table.ddl or f"{table.name} ({columns})"
        links = ", ".join(
            f"{fk.column} -> {fk.ref_table}.{fk.ref_column}" for fk in table.foreign_keys
        )
        blocks.append("\n".join(filter(None, [definition, table.description, links])))
    return "\n\n".join(blocks)


def prune_schema(
    question: str,
    schema: DatabaseSchemaResponse,
    *,
    top_k: int | None = None,
    full: bool = False,
) -> tuple[list[TableSchema], SchemaPruningTrace]:
    tables = {table.name: table for table in schema.tables}
    documents = {
        name: Counter(
            _terms(
                " ".join(
                    [
                        name,
                        table.description,
                        *(column.name for column in table.columns),
                        TABLE_TERMS.get(name, ""),
                        TABLE_TERMS.get(name, ""),
                    ]
                )
            )
        )
        for name, table in tables.items()
    }
    total = len(tables)
    avg_length = sum(map(Counter.total, documents.values())) / max(total, 1) or 1
    scores = dict.fromkeys(tables, 0.0)
    terms = set(_terms(question))
    for term in sorted(terms):
        frequency = sum(term in doc for doc in documents.values())
        idf = math.log1p((total - frequency + 0.5) / (frequency + 0.5))
        for name, doc in documents.items():
            length_factor = 1.2 * (0.25 + 0.75 * doc.total() / avg_length)
            scores[name] += idf * 2.2 * doc[term] / (doc[term] + length_factor)

    if top_k is None:
        # Region-level category revenue needs the four-table catalog join plus users.
        by_category = terms & {"category", "categories", "品类", "类别"}
        by_region = terms & {"region", "区域", "地区"}
        top_k = 5 if by_category and by_region else 4
    selected = schema.tables if full else _select_tables(tables, scores, max(1, top_k))
    tokens_full = len(_SCHEMA_TOKEN.findall(render_schema(schema.tables)))
    tokens_pruned = len(_SCHEMA_TOKEN.findall(render_schema(selected)))
    return selected, SchemaPruningTrace(
        total_tables=total,
        selected_tables=[table.name for table in selected],
        table_scores=scores,
        tokens_full=tokens_full,
        tokens_pruned=tokens_pruned,
        token_saved_pct=100 * (tokens_full - tokens_pruned) / tokens_full if tokens_full else 0,
    )


def _select_tables(
    tables: dict[str, TableSchema],
    scores: dict[str, float],
    top_k: int,
) -> list[TableSchema]:
    if not tables:
        return []
    ranked = sorted(tables, key=lambda name: (-scores[name], name))
    # A seed adds only its immediate outbound references. Evaluate combinations
    # under the table budget so an early seed cannot crowd out a strong join path.
    closures = {
        name: {name} | {fk.ref_table for fk in table.foreign_keys if fk.ref_table in tables}
        for name, table in tables.items()
    }
    seeds = [name for name in ranked if scores[name] > 0] or ranked[:1]
    best = closures[ranked[0]]
    best_score = (-1.0, -len(best))
    for size in range(1, min(top_k, len(seeds)) + 1):
        for group in combinations(seeds, size):
            chosen = set().union(*(closures[name] for name in group))
            if len(chosen) > top_k:
                continue
            score = (math.fsum(scores[name] for name in chosen), -len(chosen))
            if score > best_score:
                best, best_score = chosen, score

    if len(best) < min(2, top_k):
        for name in ranked:
            candidate = best | closures[name]
            if len(best) < len(candidate) <= top_k:
                best = candidate
                break
    return [tables[name] for name in ranked if name in best]
