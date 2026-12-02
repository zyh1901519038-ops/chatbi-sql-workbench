"""Deterministic e-commerce and SaaS demo data and bilingual schema metadata."""

from __future__ import annotations

import random
import sqlite3
from contextlib import closing
from datetime import date, datetime, time, timedelta
from pathlib import Path

START = date(2025, 1, 1)
END = date(2026, 12, 31)
REQUIRED = "NOT NULL"
PK = "INTEGER PRIMARY KEY"
TEXT = f"TEXT {REQUIRED}"
INT = f"INTEGER {REQUIRED}"
REAL = f"REAL {REQUIRED}"

# Column definitions share a source with the metadata shown in the schema browser.
TABLES = {
    "users": (
        "Customer accounts / 电商与 SaaS 客户账户",
        {
            "user_id": (PK, "Customer identifier / 客户主键"),
            "name": (TEXT, "Synthetic customer name / 模拟客户姓名"),
            "email": (f"{TEXT} UNIQUE", "Synthetic unique email / 模拟唯一邮箱"),
            "country": (TEXT, "ISO country code / 国家代码"),
            "region": (TEXT, "Sales region: NA, APAC, EMEA / 销售区域"),
            "segment": (TEXT, "Customer tier: enterprise, smb, consumer / 客户等级"),
            "acquisition_channel": (TEXT, "Signup acquisition channel / 注册获客渠道"),
            "signup_date": (TEXT, "Account signup date (YYYY-MM-DD) / 注册日期"),
            "is_active": (INT, "Active account flag (1 or 0) / 账户启用标记"),
        },
    ),
    "categories": (
        "Product category hierarchy / 商品类目层级",
        {
            "category_id": (PK, "Category identifier / 类目主键"),
            "name": (f"{TEXT} UNIQUE", "Category name / 类目名称"),
            "parent_category": ("TEXT", "Parent grouping / 上级类目组"),
            "margin_target_pct": (REAL, "Target gross margin as a ratio / 目标毛利率（比例）"),
        },
    ),
    "products": (
        "Product catalog and inventory / 商品目录与库存",
        {
            "product_id": (PK, "Product identifier / 商品主键"),
            "sku": (f"{TEXT} UNIQUE", "Stock keeping unit / 库存单位编码"),
            "name": (TEXT, "Product display name / 商品名称"),
            "category_id": (
                f"{INT} REFERENCES categories(category_id)",
                "Product category / 所属类目",
            ),
            "unit_price": (REAL, "Catalog price per unit (USD) / 标价（美元）"),
            "unit_cost": (REAL, "Cost per unit (USD) / 单位成本（美元）"),
            "stock_qty": (INT, "Available units / 可售库存"),
            "is_active": (INT, "Active listing flag (1 or 0) / 上架状态"),
        },
    ),
    "orders": (
        "Order headers and net amounts / 订单及实付金额",
        {
            "order_id": (PK, "Order identifier / 订单主键"),
            "user_id": (f"{INT} REFERENCES users(user_id)", "Customer placing order / 下单客户"),
            "campaign_id": (
                "INTEGER REFERENCES marketing_campaigns(campaign_id)",
                "Attributed campaign, if any / 归因营销活动，可为空",
            ),
            "order_date": (TEXT, "Order placement date (YYYY-MM-DD) / 下单日期"),
            "status": (TEXT, "Order lifecycle status / 订单状态"),
            "payment_method": (TEXT, "Payment method / 支付方式"),
            "subtotal_amount": (REAL, "Sum before discounts (USD) / 折前小计（美元）"),
            "discount_amount": (f"{REAL} DEFAULT 0.0", "Total discount (USD) / 优惠总额（美元）"),
            "total_amount": (REAL, "Order amount after discounts (USD) / 折后总额（美元）"),
            "region": (TEXT, "Customer sales region at order placement / 下单时所属销售区域"),
        },
    ),
    "order_items": (
        "Order lines and discounts / 订单商品明细与优惠",
        {
            "item_id": (PK, "Order-line identifier / 明细主键"),
            "order_id": (f"{INT} REFERENCES orders(order_id)", "Parent order / 所属订单"),
            "product_id": (f"{INT} REFERENCES products(product_id)", "Purchased product / 商品"),
            "quantity": (INT, "Purchased units / 购买数量"),
            "unit_price": (REAL, "Sale price per unit before discount (USD) / 成交单价（美元）"),
            "line_total": (REAL, "Line amount after discount (USD) / 行折后金额（美元）"),
            "discount_amount": (REAL, "Line discount (USD) / 行优惠金额（美元）"),
        },
    ),
    "subscriptions": (
        "Recurring SaaS plans and MRR / SaaS 订阅与月度经常性收入",
        {
            "subscription_id": (PK, "Subscription identifier / 订阅主键"),
            "user_id": (f"{INT} REFERENCES users(user_id)", "Subscriber account / 订阅账户"),
            "plan_tier": (TEXT, "Subscription plan tier / 订阅套餐等级"),
            "billing_cycle": (TEXT, "Monthly or annual billing / 月付或年付"),
            "mrr_amount": (REAL, "Monthly-normalized recurring fee (USD) / 折算月费（美元）"),
            "start_date": (TEXT, "Subscription start date / 订阅开始日期"),
            "end_date": ("TEXT", "Churn date when applicable / 流失日期，可为空"),
            "status": (TEXT, "Subscription lifecycle status / 订阅状态"),
        },
    ),
    "support_tickets": (
        "Support tickets, SLA and feedback / 客服工单、SLA 与满意度",
        {
            "ticket_id": (PK, "Support ticket identifier / 工单主键"),
            "user_id": (f"{INT} REFERENCES users(user_id)", "Requesting customer / 提单客户"),
            "order_id": ("INTEGER REFERENCES orders(order_id)", "Related order, if any / 关联订单"),
            "category": (TEXT, "Issue category / 工单分类"),
            "priority": (TEXT, "Ticket urgency / 紧急程度"),
            "status": (TEXT, "Ticket workflow status / 处理状态"),
            "created_at": (TEXT, "Ticket creation timestamp / 创建时间"),
            "resolved_at": ("TEXT", "Resolution timestamp / 解决时间，可为空"),
            "resolution_hours": ("REAL", "Hours to resolution / 解决耗时（小时）"),
            "csat_score": ("INTEGER", "Customer satisfaction score from 1 to 5 / 满意度评分"),
            "response_hours": ("REAL", "Hours to first reply / 首次响应耗时（小时）"),
        },
    ),
    "marketing_campaigns": (
        "Campaign performance and attribution / 营销投放及订单归因",
        {
            "campaign_id": (PK, "Campaign identifier / 活动主键"),
            "name": (TEXT, "Campaign name / 活动名称"),
            "channel": (TEXT, "Advertising channel / 投放渠道"),
            "start_date": (TEXT, "Inclusive reporting period start / 统计期开始（含）"),
            "end_date": (TEXT, "Inclusive reporting period end / 统计期结束（含）"),
            "budget": (REAL, "Planned spend (USD) / 计划预算（美元）"),
            "spend": (REAL, "Actual spend (USD) / 实际花费（美元）"),
            "impressions": (INT, "Served ad impressions / 广告曝光数"),
            "clicks": (INT, "Tracked ad clicks / 广告点击数"),
            "conversion_orders": (INT, "Attributed completed orders / 归因已完成订单数"),
            "roi": (REAL, "(Attributed net sales − spend) ÷ spend / 营销投资回报率"),
        },
    ),
}

REGIONS = {
    "NA": ("US", "CA"),
    "APAC": ("CN", "JP", "SG", "AU"),
    "EMEA": ("UK", "DE", "FR"),
}
CATALOG = (
    ("Electronics", "Hardware", 0.32, ("USB-C Dock", "4K Monitor", "Studio Headset")),
    ("SaaS Tools", "Software", 0.70, ("Analytics Seat", "Audit Add-on", "Team Workspace")),
    ("Home & Office", "Hardware", 0.38, ("Desk Lamp", "Monitor Arm", "Standing Desk")),
    ("Wearables", "Hardware", 0.30, ("Activity Tracker", "Running Watch", "Sleep Band")),
    ("Cloud Credits", "Software", 0.58, ("Storage Pack", "Compute Pack", "GPU Credits")),
    ("Accessories", "Hardware", 0.42, ("Braided Cable", "Travel Case", "Wireless Charger")),
)
CAMPAIGN_CHANNELS = ("paid_search", "social", "email", "affiliate", "display")


def _random_date(rng: random.Random, start: date, end: date) -> date:
    return start + timedelta(days=rng.randint(0, (end - start).days))


def _insert(connection: sqlite3.Connection, table: str, rows: list[tuple]) -> None:
    columns = TABLES[table][1]
    markers = ", ".join("?" for _ in columns)
    connection.executemany(
        f"INSERT INTO {table} ({', '.join(columns)}) VALUES ({markers})",
        (
            tuple(value.isoformat() if isinstance(value, date) else value for value in row)
            for row in rows
        ),
    )


def _seed_catalog(connection: sqlite3.Connection, rng: random.Random) -> list[tuple]:
    categories = []
    products = []
    variants = ("Standard", "Plus", "Pro", "Bundle")
    for category_id, (name, parent, margin, names) in enumerate(CATALOG, 1):
        categories.append((category_id, name, parent, margin))
        for item in names:
            for variant in variants:
                product_id = len(products) + 1
                price = rng.randrange(15, 500) - 0.01
                cost = round(price * (1 - margin) * rng.uniform(0.85, 1.12), 2)
                products.append(
                    (
                        product_id,
                        f"C{category_id}-{product_id:04d}",
                        f"{item} {variant}",
                        category_id,
                        price,
                        cost,
                        rng.randint(0, 600),
                        int(rng.random() < 0.95),
                    )
                )
    _insert(connection, "categories", categories)
    _insert(connection, "products", products)
    return products


def _seed_users(connection: sqlite3.Connection, rng: random.Random) -> list[tuple]:
    first_names = ("Avery", "Jordan", "Mei", "Hana", "Noor", "Alex", "Samira", "Lucas")
    last_names = ("Chen", "Sharma", "Martin", "Kim", "Garcia", "Ng", "Meyer", "Wilson")
    channels = ("organic", "paid_search", "social", "referral", "partner")
    segments = ("enterprise", "smb", "consumer")
    users = []
    for user_id in range(1, 501):
        region = rng.choice(tuple(REGIONS))
        signup = START if user_id <= 60 else _random_date(rng, START, END)
        users.append(
            (
                user_id,
                f"{rng.choice(first_names)} {rng.choice(last_names)}",
                f"customer{user_id:04d}@example.com",
                rng.choice(REGIONS[region]),
                region,
                rng.choices(segments, (1, 3, 6))[0],
                rng.choice(channels),
                signup,
                int(rng.random() < 0.90),
            )
        )
    _insert(connection, "users", users)
    return users


def _seed_sales(
    connection: sqlite3.Connection, rng: random.Random, users: list[tuple], products: list[tuple]
) -> list[tuple]:
    orders = []
    items = []
    campaigns = []
    statuses = ("completed", "refunded", "cancelled", "pending")
    payments = ("credit_card", "wallet", "bank_transfer", "invoice")
    for campaign_id in range(1, 25):
        year, month = divmod(campaign_id - 1, 12)
        start = date(START.year + year, month + 1, 1)
        end = (start.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)
        channel = CAMPAIGN_CHANNELS[(campaign_id - 1) % len(CAMPAIGN_CHANNELS)]
        budget = rng.randrange(3000, 15001, 250)
        spend = round(budget * rng.uniform(0.65, 0.99), 2)
        impressions = rng.randint(35_000, 400_000)
        clicks = int(impressions * rng.uniform(0.015, 0.075))
        conversions = 0
        revenue_cents = 0
        for _ in range(72 + 3 * campaign_id + (20 if month in (10, 11) else 0)):
            order_id = len(orders) + 1
            placed = _random_date(rng, start, end)
            user = rng.choice([user for user in users if user[7] <= placed])
            status = rng.choices(statuses, (84, 6, 6, 4))[0]
            attributed = campaign_id if rng.random() < 0.37 else None
            subtotal = discount = 0
            for product in rng.sample(products, rng.choices((1, 2, 3, 4), (2, 4, 3, 1))[0]):
                quantity = rng.choices((1, 2, 3, 5), (7, 3, 1, 1))[0]
                price_cents = round(product[4] * 100)
                gross = quantity * price_cents
                savings = round(gross * rng.choices((0, 0.05, 0.10, 0.20), (6, 2, 2, 1))[0])
                items.append(
                    (
                        len(items) + 1,
                        order_id,
                        product[0],
                        quantity,
                        product[4],
                        (gross - savings) / 100,
                        savings / 100,
                    )
                )
                subtotal += gross
                discount += savings
            net = subtotal - discount
            if attributed and status == "completed":
                conversions += 1
                revenue_cents += net
            orders.append(
                (
                    order_id,
                    user[0],
                    attributed,
                    placed,
                    status,
                    rng.choices(payments, (7, 3, 1, 1))[0],
                    subtotal / 100,
                    discount / 100,
                    net / 100,
                    user[4],
                )
            )
        campaigns.append(
            (
                campaign_id,
                f"{start:%Y-%m} {channel.replace('_', ' ').title()}",
                channel,
                start,
                end,
                budget,
                spend,
                impressions,
                clicks,
                conversions,
                round((revenue_cents / 100 - spend) / spend, 4),
            )
        )
    _insert(connection, "marketing_campaigns", campaigns)
    _insert(connection, "orders", orders)
    _insert(connection, "order_items", items)
    return orders


def _seed_services(
    connection: sqlite3.Connection, rng: random.Random, users: list[tuple], orders: list[tuple]
) -> None:
    plans = {"free": 0, "starter": 19, "pro": 59, "enterprise": 299}
    subscriptions = []
    for subscription_id, user in enumerate(rng.sample(users, 400), 1):
        plan = rng.choices(tuple(plans), (4, 3, 3, 1))[0]
        cycle = rng.choices(("monthly", "annual"), (3, 1))[0]
        start = _random_date(rng, user[7], END)
        status = rng.choices(("active", "churned", "paused", "trial"), (75, 12, 5, 8))[0]
        end = _random_date(rng, start, END) if status == "churned" else None
        mrr = round(plans[plan] * (0.8 if cycle == "annual" else 1), 2)
        subscriptions.append((subscription_id, user[0], plan, cycle, mrr, start, end, status))
    _insert(connection, "subscriptions", subscriptions)

    tickets = []
    categories = ("billing", "technical", "shipping", "refund", "account")
    priorities = ("low", "medium", "high", "urgent")
    for ticket_id in range(1, 601):
        order = rng.choice(orders) if rng.random() < 0.65 else None
        user = users[order[1] - 1] if order else rng.choice(users)
        category = rng.choice(categories if order else ("billing", "technical", "account"))
        priority = rng.choices(priorities, (3, 6, 2, 1))[0]
        status = rng.choices(("open", "in_progress", "resolved", "closed"), (1, 1, 3, 6))[0]
        day = _random_date(rng, order[3] if order else user[7], END)
        created = datetime.combine(day, time(rng.randint(8, 17), rng.randrange(60)))
        available_hours = (datetime.combine(END, time(23, 59)) - created).total_seconds() / 3600
        response = round(
            min(available_hours, rng.uniform(0.25, (18, 10, 4, 1)[priorities.index(priority)])), 2
        )
        resolved = hours = score = None
        if status in ("resolved", "closed"):
            hours = round(min(available_hours, response + rng.uniform(1, 75)), 2)
            resolved = created + timedelta(hours=hours)
            if rng.random() < 0.80:
                score = rng.choices((1, 2, 3, 4, 5), (1, 2, 5, 8, 10))[0]
        tickets.append(
            (
                ticket_id,
                user[0],
                order[0] if order else None,
                category,
                priority,
                status,
                created.isoformat(sep=" ", timespec="seconds"),
                resolved.isoformat(sep=" ", timespec="seconds") if resolved else None,
                hours,
                score,
                None if status == "open" else response,
            )
        )
    _insert(connection, "support_tickets", tickets)


def seed_database(path: str | Path) -> None:
    """Initialize an empty demo database atomically, including concurrent first starts."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path)) as connection, connection:
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("BEGIN IMMEDIATE")
        version = connection.execute("PRAGMA user_version").fetchone()[0]
        if version == 1:
            return
        if version != 0:
            raise ValueError(f"Unsupported demo database version: {version}")
        for table, (_, columns) in TABLES.items():
            definitions = ",\n    ".join(f"{name} {spec}" for name, (spec, _) in columns.items())
            connection.execute(f"CREATE TABLE {table} (\n    {definitions}\n)")
        rng = random.Random(20261202)
        products = _seed_catalog(connection, rng)
        users = _seed_users(connection, rng)
        orders = _seed_sales(connection, rng, users, products)
        _seed_services(connection, rng, users, orders)
        connection.execute("PRAGMA user_version = 1")
