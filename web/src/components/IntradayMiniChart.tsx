import React, { useEffect, useRef } from "react";
import * as echarts from "echarts";
import type { IntradaySeries, RealtimeQuote } from "../types/api";
import { fmtSigned } from "../lib/format";

interface IntradayMiniChartProps {
  quote: RealtimeQuote;
  seriesData?: IntradaySeries;
  isLarge?: boolean;
  isDark: boolean;
}

export const IntradayMiniChart: React.FC<IntradayMiniChartProps> = ({
  quote,
  seriesData,
  isLarge = false,
  isDark,
}) => {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const chartRef = useRef<echarts.ECharts | null>(null);

  useEffect(() => {
    const el = containerRef.current;
    if (!el) return;
    const chart = echarts.init(el);
    chartRef.current = chart;

    const ro = new ResizeObserver(() => {
      chart.resize();
    });
    ro.observe(el);

    return () => {
      ro.disconnect();
      chart.dispose();
      chartRef.current = null;
    };
  }, []);

  useEffect(() => {
    const chart = chartRef.current;
    if (!chart) return;

    const bars = seriesData?.bars || [];
    const preClose = Number(seriesData?.pre_close || quote.pre_close || 0);
    const times = bars.map((b) => b.hhmm);
    const amts = bars.map((b) => b.amount_wan);
    const bases = bars.map((b) => b.baseline_wan);
    const prices = bars.map((b) => b.price);

    const isUp = Number(quote.pct_chg || 0) >= 0;
    const lineColor = isUp ? "#ef4444" : "#10b981";
    const areaTop = isUp ? "rgba(239, 68, 68, 0.24)" : "rgba(16, 185, 129, 0.24)";
    const areaBot = isUp ? "rgba(239, 68, 68, 0.01)" : "rgba(16, 185, 129, 0.01)";

    let pMin = prices.length ? Math.min(...prices) : preClose;
    let pMax = prices.length ? Math.max(...prices) : preClose;
    if (preClose > 0) {
      pMin = Math.min(pMin, preClose);
      pMax = Math.max(pMax, preClose);
    }
    const pad = Math.max((pMax - pMin) * 0.12, preClose * 0.002 || 0.005);
    const maxAmt = Math.max(...amts, ...bases, 1);

    const axisLabelColor = isDark ? "#94a3b8" : "#64748b";
    const splitLineColor = isDark ? "rgba(148, 163, 184, 0.12)" : "rgba(100, 116, 139, 0.14)";

    chart.setOption(
      {
        animation: false,
        backgroundColor: "transparent",
        tooltip: {
          trigger: "axis",
          confine: true,
          backgroundColor: isDark ? "rgba(15, 23, 42, 0.95)" : "rgba(255, 255, 255, 0.96)",
          borderColor: isDark ? "#334155" : "#e2e8f0",
          textStyle: { color: isDark ? "#f1f5f9" : "#0f172a", fontSize: isLarge ? 12 : 11 },
          formatter: (params: unknown) => {
            const arr = params as Array<{ dataIndex: number }>;
            if (!arr?.length) return "";
            const b = bars[arr[0].dataIndex];
            if (!b) return "";
            const pct = preClose > 0 ? ((b.price - preClose) / preClose) * 100 : 0;
            const pctColor = pct >= 0 ? "#ef4444" : "#10b981";
            return `
              <div style="font-weight:700;margin-bottom:4px">${b.hhmm}</div>
              <div>价格：<b>${Number(b.price).toFixed(3)}</b> (<span style="color:${pctColor};font-weight:600">${fmtSigned(pct, 2, "%")}</span>)</div>
              <div>分钟成交：<b>${b.amount_wan.toFixed(0)} 万</b></div>
              <div>10日基线：${b.baseline_wan.toFixed(0)} 万 ｜ 量比：<b>${b.vol_ratio.toFixed(2)}x</b></div>
            `;
          },
        },
        legend: isLarge
          ? {
              data: ["分时价格", "分钟成交额(万)", "10日同时段基线(万)"],
              textStyle: { color: axisLabelColor },
              top: 4,
            }
          : { show: false },
        grid: isLarge
          ? { left: 58, right: 58, top: 42, bottom: 30 }
          : { left: 6, right: 44, top: 10, bottom: 20 },
        xAxis: {
          type: "category",
          data: times,
          boundaryGap: false,
          axisLine: { lineStyle: { color: splitLineColor } },
          axisTick: { show: false },
          axisLabel: {
            color: axisLabelColor,
            fontSize: isLarge ? 11 : 10,
            interval: (_idx: number, val: string) =>
              isLarge
                ? ["09:30", "10:30", "11:30", "14:00", "15:00"].includes(val)
                : ["09:30", "11:30", "15:00"].includes(val),
          },
        },
        yAxis: [
          {
            type: "value",
            name: isLarge ? "万元" : "",
            max: isLarge ? undefined : maxAmt * 2.65,
            axisLabel: { show: isLarge, color: axisLabelColor, fontSize: 11 },
            splitLine: { show: false },
          },
          {
            type: "value",
            name: isLarge ? "价格" : "",
            min: Number((pMin - pad).toFixed(4)),
            max: Number((pMax + pad).toFixed(4)),
            splitNumber: isLarge ? 5 : 3,
            axisLabel: {
              color: axisLabelColor,
              fontSize: isLarge ? 11 : 10,
              formatter: (v: number) => Number(v).toFixed(3),
            },
            splitLine: { lineStyle: { color: splitLineColor, type: "dashed" } },
          },
        ],
        series: [
          {
            name: "分钟成交额(万)",
            type: "bar",
            yAxisIndex: 0,
            barMaxWidth: isLarge ? 6 : 3,
            data: amts.map((v, idx) => ({
              value: v,
              itemStyle: {
                color:
                  bases[idx] > 0 && v >= bases[idx] * 3
                    ? "rgba(239, 68, 68, 0.9)"
                    : "rgba(59, 130, 246, 0.45)",
              },
            })),
          },
          {
            name: "10日同时段基线(万)",
            type: "line",
            yAxisIndex: 0,
            symbol: "none",
            lineStyle: { color: "#f59e0b", type: "dashed", width: 1.15, opacity: 0.9 },
            data: bases,
          },
          {
            name: "分时价格",
            type: "line",
            yAxisIndex: 1,
            symbol: "none",
            lineStyle: { color: lineColor, width: isLarge ? 2.1 : 1.65 },
            areaStyle: {
              color: new echarts.graphic.LinearGradient(0, 0, 0, 1, [
                { offset: 0, color: areaTop },
                { offset: 1, color: areaBot },
              ]),
            },
            markLine:
              preClose > 0
                ? {
                    silent: true,
                    symbol: "none",
                    label: {
                      show: isLarge,
                      formatter: `昨收 ${preClose.toFixed(3)}`,
                      color: axisLabelColor,
                      fontSize: 10,
                    },
                    lineStyle: { color: axisLabelColor, type: "dotted", width: 1, opacity: 0.75 },
                    data: [{ yAxis: preClose }],
                  }
                : undefined,
            data: prices,
          },
        ],
      },
      true
    );
  }, [quote, seriesData, isLarge, isDark]);

  return (
    <div
      ref={containerRef}
      className={isLarge ? "h-[420px] w-full" : "h-[180px] w-full"}
    />
  );
};
