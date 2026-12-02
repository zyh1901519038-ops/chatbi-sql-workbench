import "@testing-library/jest-dom/vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import { SmartChart } from "../components/SmartChart";
import type { ChartSpec, QueryResultData } from "../types/api";

const SAMPLE_RESULT: QueryResultData = {
  columns: ["category", "revenue", "orders"],
  rows: [
    { category: "Electronics", revenue: 125000, orders: 420 },
    { category: "Cloud SaaS", revenue: 98000, orders: 310 },
    { category: "Accessories", revenue: 45000, orders: 215 },
  ],
  row_count: 3,
  truncated: false,
  execution_ms: 3.5,
};

describe("SmartChart native SVG visualization", () => {
  afterEach(() => cleanup());

  it("renders KPI cards for chart_type='kpi'", () => {
    const spec: ChartSpec = {
      chart_type: "kpi",
      title: "Total GMV",
      x_key: null,
      y_keys: ["revenue", "orders"],
      series_label: null,
      reason: "Single row aggregate",
    };
    render(<SmartChart spec={spec} result={SAMPLE_RESULT} />);
    expect(screen.getByTestId("chart-kpi")).toBeInTheDocument();
    expect(screen.getByText("125,000")).toBeInTheDocument();
  });

  it("renders native SVG bar chart for chart_type='bar'", () => {
    const spec: ChartSpec = {
      chart_type: "bar",
      title: "Revenue by Category",
      x_key: "category",
      y_keys: ["revenue"],
      series_label: null,
      reason: "Categorical comparison",
    };
    render(<SmartChart spec={spec} result={SAMPLE_RESULT} />);
    const barChart = screen.getByTestId("chart-bar");
    expect(barChart).toBeInTheDocument();
    expect(barChart.querySelectorAll("svg rect").length).toBeGreaterThanOrEqual(3);
  });

  it("renders native SVG line chart for chart_type='line'", () => {
    const spec: ChartSpec = {
      chart_type: "line",
      title: "Monthly Trend",
      x_key: "category",
      y_keys: ["revenue"],
      series_label: null,
      reason: "Time series",
    };
    render(<SmartChart spec={spec} result={SAMPLE_RESULT} />);
    const lineChart = screen.getByTestId("chart-line");
    expect(lineChart).toBeInTheDocument();
    expect(lineChart.querySelector("svg polyline")).toBeInTheDocument();
    expect(lineChart.querySelectorAll("svg circle").length).toBe(3);
  });

  it("renders native SVG pie/donut chart for chart_type='pie'", () => {
    const spec: ChartSpec = {
      chart_type: "pie",
      title: "Revenue Share",
      x_key: "category",
      y_keys: ["revenue"],
      series_label: null,
      reason: "Part-to-whole share",
    };
    render(<SmartChart spec={spec} result={SAMPLE_RESULT} />);
    const pieChart = screen.getByTestId("chart-pie");
    expect(pieChart).toBeInTheDocument();
    expect(pieChart.querySelectorAll("svg path").length).toBe(3);
  });

  it("supports switching between chart view and data table view", () => {
    const spec: ChartSpec = {
      chart_type: "bar",
      title: "Category Sales",
      x_key: "category",
      y_keys: ["revenue"],
      series_label: null,
      reason: "Categorical",
    };
    render(<SmartChart spec={spec} result={SAMPLE_RESULT} />);
    expect(screen.getByTestId("chart-bar")).toBeInTheDocument();

    fireEvent.click(screen.getByTestId("view-toggle-table"));
    expect(screen.getByTestId("data-table")).toBeInTheDocument();
    expect(screen.getByText("Electronics")).toBeInTheDocument();

    fireEvent.click(screen.getByTestId("view-toggle-chart"));
    expect(screen.getByTestId("chart-bar")).toBeInTheDocument();
  });

  it("renders DataTable directly when chart_type='table'", () => {
    const spec: ChartSpec = {
      chart_type: "table",
      title: "Raw Rows",
      x_key: null,
      y_keys: [],
      series_label: null,
      reason: "Many columns",
    };
    render(<SmartChart spec={spec} result={SAMPLE_RESULT} />);
    expect(screen.getByTestId("data-table")).toBeInTheDocument();
    expect(screen.getByTestId("export-csv-btn")).toBeInTheDocument();
  });
});
