"use client";

/** 24h market-wide drop%/loss% trend (ECharts line chart), up to the replay `as_of`. */

import ReactECharts from "echarts-for-react";

import { useTheme } from "@/lib/theme-provider";
import type { TrendPoint } from "@/lib/types";

interface TrendChartProps {
  trend: TrendPoint[];
}

export function TrendChart({ trend }: TrendChartProps) {
  const { theme } = useTheme();
  const axisColor = theme === "dark" ? "#9ca3af" : "#6b7280";
  const splitLineColor = theme === "dark" ? "#27272a" : "#e5e7eb";

  const timestamps = trend.map((p) => p.ts_local.replace("T", " ").slice(5, 16));
  const dropSeries = trend.map((p) => p.avg_drop_pct);
  const lossSeries = trend.map((p) => p.avg_loss_pct);

  const option = {
    backgroundColor: "transparent",
    textStyle: { color: axisColor },
    grid: { left: 48, right: 16, top: 36, bottom: 32 },
    legend: { top: 0, textStyle: { color: axisColor } },
    tooltip: { trigger: "axis" },
    xAxis: {
      type: "category",
      data: timestamps,
      axisLabel: { color: axisColor, fontSize: 10 },
      axisLine: { lineStyle: { color: splitLineColor } },
    },
    yAxis: {
      type: "value",
      name: "%",
      axisLabel: { color: axisColor, fontSize: 10 },
      splitLine: { lineStyle: { color: splitLineColor } },
    },
    series: [
      {
        name: "Drop %",
        type: "line",
        data: dropSeries,
        smooth: true,
        showSymbol: false,
        lineStyle: { color: "#6366f1" },
        itemStyle: { color: "#6366f1" },
      },
      {
        name: "Transport loss %",
        type: "line",
        data: lossSeries,
        smooth: true,
        showSymbol: false,
        lineStyle: { color: "#ef4444" },
        itemStyle: { color: "#ef4444" },
      },
    ],
  };

  return <ReactECharts option={option} style={{ height: 280 }} notMerge />;
}
