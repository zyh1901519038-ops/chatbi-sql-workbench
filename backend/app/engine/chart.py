"""Infer a chart from the values in a query result."""

import math
import re

from app.schemas import ChartSpec, QueryResultData

_DATE = re.compile(r"\d{4}-\d{2}(?:-\d{2}(?:[ T].*)?)?")


def recommend_chart(result: QueryResultData) -> ChartSpec:
    numeric = []
    dates = []
    categories = []
    for column in result.columns:
        values = [row[column] for row in result.rows if row.get(column) is not None]
        if not values:
            continue
        if all(
            isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)
            for value in values
        ):
            numeric.append(column)
        elif all(isinstance(value, str) and _DATE.fullmatch(value) for value in values):
            dates.append(column)
        elif all(isinstance(value, str) for value in values):
            categories.append(column)

    if result.row_count == 1 and 1 <= len(numeric) <= 3:
        return ChartSpec(
            chart_type="kpi",
            title="关键指标",
            y_keys=numeric,
            reason="单行结果包含少量数值指标，适合用指标卡展示。",
        )
    if dates and numeric:
        return ChartSpec(
            chart_type="line",
            title="时间趋势",
            x_key=dates[0],
            y_keys=numeric,
            reason="结果包含时间与数值列，折线图可展示随时间变化的趋势。",
        )
    if categories and numeric:
        category = categories[0]
        metric = numeric[0]
        labels = {row.get(category) for row in result.rows}
        values = [row.get(metric) for row in result.rows]
        if (
            not result.truncated
            and len(numeric) == 1
            and 2 <= len(labels) == len(values) <= 6
            and None not in labels
            and all(value is not None and value >= 0 for value in values)
            and any(values)
        ):
            return ChartSpec(
                chart_type="pie",
                title="分类占比",
                x_key=category,
                y_keys=numeric,
                reason="类别较少，且单项指标非负、总和大于零，适合展示各类占比。",
            )
        return ChartSpec(
            chart_type="bar",
            title="分类对比",
            x_key=category,
            y_keys=numeric,
            reason="结果包含类别与数值列，柱状图便于比较不同类别。",
        )
    return ChartSpec(chart_type="table", title="查询结果", reason="表格可完整呈现结果明细。")
