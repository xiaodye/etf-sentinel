import React, { useEffect, useRef } from "react";
import * as echarts from "echarts";
import type {
  ChartPeriod,
  DailySubPane,
  IntradaySeries,
  KlineSeries,
  RealtimeQuote,
} from "../types/api";
import { fmtSigned } from "../lib/format";

interface IntradayMiniChartProps {
  quote: RealtimeQuote;
  period: ChartPeriod;
  intradayData?: IntradaySeries;
  klineData?: KlineSeries;
  dailySubPane?: DailySubPane;
  isLarge?: boolean;
  isDark: boolean;
}

const UP_COLOR = "#ef4444";
const DOWN_COLOR = "#10b981";
const VWAP_COLOR = "#f59e0b";
const MA_COLORS = {
  ma5: "#f59e0b",
  ma10: "#3b82f6",
  ma20: "#a855f7",
  ma60: "#14b8a6",
};

export const IntradayMiniChart: React.FC<IntradayMiniChartProps> = ({
  quote,
  period,
  intradayData,
  klineData,
  dailySubPane = "volume",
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

    const axisLabelColor = isDark ? "#94a3b8" : "#64748b";
    const splitLineColor = isDark ? "rgba(148, 163, 184, 0.11)" : "rgba(100, 116, 139, 0.14)";
    const tooltipBg = isDark ? "rgba(15, 23, 42, 0.95)" : "rgba(255, 255, 255, 0.97)";
    const tooltipBorder = isDark ? "#334155" : "#e2e8f0";
    const tooltipText = isDark ? "#f1f5f9" : "#0f172a";

    // ==================== 1. 分时上下独立双窗格 ====================
    if (period === "intraday") {
      const bars = intradayData?.bars || [];
      const preClose = Number(intradayData?.pre_close || quote.pre_close || 0);
      const times = bars.map((b) => b.hhmm);
      const prices = bars.map((b) => b.price);
      const vwaps = bars.map((b) => b.vwap || b.price);
      const amts = bars.map((b) => b.amount_wan);
      const bases = bars.map((b) => b.baseline_wan);

      const isUp = Number(quote.pct_chg || 0) >= 0;
      const lineColor = isUp ? UP_COLOR : DOWN_COLOR;
      const areaTop = isUp ? "rgba(239, 68, 68, 0.22)" : "rgba(16, 185, 129, 0.22)";
      const areaBot = isUp ? "rgba(239, 68, 68, 0.01)" : "rgba(16, 185, 129, 0.01)";

      const allPriceVals = [...prices, ...vwaps].filter((v) => v > 0);
      let pMin = allPriceVals.length ? Math.min(...allPriceVals) : preClose;
      let pMax = allPriceVals.length ? Math.max(...allPriceVals) : preClose;
      if (preClose > 0) {
        pMin = Math.min(pMin, preClose);
        pMax = Math.max(pMax, preClose);
      }
      const pad = Math.max((pMax - pMin) * 0.1, preClose * 0.0018 || 0.004);

      chart.setOption(
        {
          animation: false,
          backgroundColor: "transparent",
          axisPointer: {
            link: [{ xAxisIndex: "all" }],
            lineStyle: { color: axisLabelColor, width: 1, type: "dashed" },
          },
          tooltip: {
            trigger: "axis",
            confine: true,
            backgroundColor: tooltipBg,
            borderColor: tooltipBorder,
            textStyle: { color: tooltipText, fontSize: isLarge ? 12 : 11 },
            formatter: (params: unknown) => {
              const arr = params as Array<{ dataIndex: number }>;
              if (!arr?.length) return "";
              const b = bars[arr[0].dataIndex];
              if (!b) return "";
              const pct = preClose > 0 ? ((b.price - preClose) / preClose) * 100 : 0;
              const pctColor = pct >= 0 ? UP_COLOR : DOWN_COLOR;
              return `
                <div style="font-weight:700;margin-bottom:3px">${b.hhmm}</div>
                <div>现价：<b>${b.price.toFixed(3)}</b> (<span style="color:${pctColor};font-weight:600">${fmtSigned(pct, 2, "%")}</span>)</div>
                <div>均价(VWAP)：<b style="color:${VWAP_COLOR}">${Number(b.vwap || b.price).toFixed(4)}</b></div>
                <div>分钟成交：<b>${b.amount_wan.toFixed(0)} 万</b></div>
                <div>10日基线：${b.baseline_wan.toFixed(0)} 万 ｜ 量比：<b>${b.vol_ratio.toFixed(2)}x</b></div>
              `;
            },
          },
          legend: isLarge
            ? {
                data: ["分时价格", "均价线(VWAP)", "分钟成交额(万)", "10日同时段基线(万)"],
                textStyle: { color: axisLabelColor, fontSize: 11 },
                top: 2,
              }
            : { show: false },
          grid: isLarge
            ? [
                { left: 56, right: 56, top: 32, height: "55%" },
                { left: 56, right: 56, top: "67%", height: "23%" },
              ]
            : [
                { left: 6, right: 44, top: 8, height: "55%" },
                { left: 6, right: 44, top: "69%", height: "21%" },
              ],
          xAxis: [
            {
              type: "category",
              gridIndex: 0,
              data: times,
              boundaryGap: false,
              axisLine: { lineStyle: { color: splitLineColor } },
              axisTick: { show: false },
              axisLabel: { show: false },
            },
            {
              type: "category",
              gridIndex: 1,
              data: times,
              boundaryGap: true,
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
          ],
          yAxis: [
            {
              type: "value",
              gridIndex: 0,
              position: "right",
              min: Number((pMin - pad).toFixed(4)),
              max: Number((pMax + pad).toFixed(4)),
              splitNumber: isLarge ? 4 : 3,
              axisLabel: {
                color: axisLabelColor,
                fontSize: isLarge ? 11 : 10,
                formatter: (v: number) => Number(v).toFixed(3),
              },
              splitLine: { lineStyle: { color: splitLineColor, type: "dashed" } },
            },
            {
              type: "value",
              gridIndex: 1,
              position: "right",
              splitNumber: 2,
              axisLabel: {
                show: isLarge,
                color: axisLabelColor,
                fontSize: 10,
                formatter: (v: number) => (v >= 10000 ? `${(v / 10000).toFixed(1)}亿` : `${v.toFixed(0)}`),
              },
              splitLine: { lineStyle: { color: splitLineColor, type: "dotted" } },
            },
          ],
          series: [
            {
              name: "分时价格",
              type: "line",
              xAxisIndex: 0,
              yAxisIndex: 0,
              symbol: "none",
              lineStyle: { color: lineColor, width: isLarge ? 1.9 : 1.5 },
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
            {
              name: "均价线(VWAP)",
              type: "line",
              xAxisIndex: 0,
              yAxisIndex: 0,
              symbol: "none",
              lineStyle: { color: VWAP_COLOR, width: isLarge ? 1.5 : 1.2, opacity: 0.92 },
              data: vwaps,
            },
            {
              name: "分钟成交额(万)",
              type: "bar",
              xAxisIndex: 1,
              yAxisIndex: 1,
              barMaxWidth: isLarge ? 5 : 3,
              data: amts.map((v, idx) => {
                const b = bars[idx];
                const isSpike = bases[idx] > 0 && v >= bases[idx] * 3;
                const upBar = (b?.dir ?? 1) >= 0;
                return {
                  value: v,
                  itemStyle: {
                    color: isSpike
                      ? "#f43f5e"
                      : upBar
                      ? "rgba(239, 68, 68, 0.72)"
                      : "rgba(16, 185, 129, 0.72)",
                    borderColor: isSpike ? "#fbbf24" : undefined,
                    borderWidth: isSpike ? 0.8 : 0,
                  },
                };
              }),
            },
            {
              name: "10日同时段基线(万)",
              type: "line",
              xAxisIndex: 1,
              yAxisIndex: 1,
              symbol: "none",
              lineStyle: { color: "#f59e0b", type: "dashed", width: 1.1, opacity: 0.85 },
              data: bases,
            },
          ],
        },
        true
      );
      return;
    }

    // ==================== 2. 多周期 K 线上下独立双窗格 ====================
    const allBars = klineData?.bars || [];
    const viewBars = isLarge ? allBars : allBars.slice(-52);
    const times = viewBars.map((b) =>
      period === "1d" || period === "1w" ? b.time.slice(5) : b.time.slice(5, 16)
    );
    // ECharts candlestick 顺序: [open, close, lowest, highest]
    const ohlc = viewBars.map((b) => [b.open, b.close, b.low, b.high]);
    const ma5 = viewBars.map((b) => b.ma5);
    const ma10 = viewBars.map((b) => b.ma10);
    const ma20 = viewBars.map((b) => b.ma20);
    const ma60 = viewBars.map((b) => b.ma60);

    const showNetFlow = period === "1d" && dailySubPane === "net_flow";

    const subSeries = showNetFlow
      ? {
          name: "官方净申赎(亿)",
          type: "bar",
          xAxisIndex: 1,
          yAxisIndex: 1,
          barMaxWidth: isLarge ? 10 : 5,
          data: viewBars.map((b) => {
            const val = b.net_flow_yi ?? 0;
            return {
              value: val,
              itemStyle: {
                color: val >= 0 ? UP_COLOR : DOWN_COLOR,
              },
            };
          }),
        }
      : {
          name: "成交额(亿)",
          type: "bar",
          xAxisIndex: 1,
          yAxisIndex: 1,
          barMaxWidth: isLarge ? 10 : 5,
          data: viewBars.map((b) => {
            const isUpBar = b.close >= b.open;
            return {
              value: period === "1d" || period === "1w" ? b.amount_yi : b.amount_wan,
              itemStyle: {
                color: isUpBar ? "rgba(239, 68, 68, 0.78)" : "rgba(16, 185, 129, 0.78)",
              },
            };
          }),
        };

    chart.setOption(
      {
        animation: false,
        backgroundColor: "transparent",
        axisPointer: {
          link: [{ xAxisIndex: "all" }],
          lineStyle: { color: axisLabelColor, width: 1, type: "dashed" },
        },
        tooltip: {
          trigger: "axis",
          confine: true,
          backgroundColor: tooltipBg,
          borderColor: tooltipBorder,
          textStyle: { color: tooltipText, fontSize: isLarge ? 12 : 11 },
          formatter: (params: unknown) => {
            const arr = params as Array<{ dataIndex: number }>;
            if (!arr?.length) return "";
            const b = viewBars[arr[0].dataIndex];
            if (!b) return "";
            const pctColor = b.pct_chg >= 0 ? UP_COLOR : DOWN_COLOR;
            const flowLine =
              b.net_flow_yi !== null && b.net_flow_yi !== undefined
                ? `<div>官方净申赎：<b style="color:${b.net_flow_yi >= 0 ? UP_COLOR : DOWN_COLOR}">${fmtSigned(b.net_flow_yi, 2, " 亿")}</b></div>`
                : "";
            return `
              <div style="font-weight:700;margin-bottom:3px">${b.time}</div>
              <div>开/收：<b>${b.open.toFixed(3)}</b> / <b>${b.close.toFixed(3)}</b> (<span style="color:${pctColor};font-weight:600">${fmtSigned(b.pct_chg, 2, "%")}</span>)</div>
              <div>高/低：${b.high.toFixed(3)} / ${b.low.toFixed(3)}</div>
              <div>成交额：<b>${b.amount_yi >= 1 ? `${b.amount_yi.toFixed(2)} 亿` : `${b.amount_wan.toFixed(0)} 万`}</b></div>
              ${flowLine}
              <div style="margin-top:2px;font-size:10px;opacity:0.9">
                <span style="color:${MA_COLORS.ma5}">MA5:${b.ma5?.toFixed(3) ?? "--"}</span> ·
                <span style="color:${MA_COLORS.ma10}">MA10:${b.ma10?.toFixed(3) ?? "--"}</span> ·
                <span style="color:${MA_COLORS.ma20}">MA20:${b.ma20?.toFixed(3) ?? "--"}</span> ·
                <span style="color:${MA_COLORS.ma60}">MA60:${b.ma60?.toFixed(3) ?? "--"}</span>
              </div>
            `;
          },
        },
        legend: isLarge
          ? {
              data: [
                "K线",
                "MA5",
                "MA10",
                "MA20",
                "MA60",
                showNetFlow ? "官方净申赎(亿)" : "成交额(亿)",
              ],
              textStyle: { color: axisLabelColor, fontSize: 11 },
              top: 2,
            }
          : { show: false },
        grid: isLarge
          ? [
              { left: 56, right: 56, top: 32, height: "52%" },
              { left: 56, right: 56, top: "63%", height: "20%" },
            ]
          : [
              { left: 6, right: 44, top: 8, height: "55%" },
              { left: 6, right: 44, top: "69%", height: "21%" },
            ],
        dataZoom: isLarge
          ? [
              {
                type: "inside",
                xAxisIndex: [0, 1],
                start: Math.max(0, Math.round((1 - 80 / Math.max(1, viewBars.length)) * 100)),
                end: 100,
              },
              {
                type: "slider",
                xAxisIndex: [0, 1],
                bottom: 6,
                height: 20,
                borderColor: splitLineColor,
                textStyle: { color: axisLabelColor },
              },
            ]
          : [],
        xAxis: [
          {
            type: "category",
            gridIndex: 0,
            data: times,
            boundaryGap: true,
            axisLine: { lineStyle: { color: splitLineColor } },
            axisTick: { show: false },
            axisLabel: { show: false },
          },
          {
            type: "category",
            gridIndex: 1,
            data: times,
            boundaryGap: true,
            axisLine: { lineStyle: { color: splitLineColor } },
            axisTick: { show: false },
            axisLabel: {
              color: axisLabelColor,
              fontSize: isLarge ? 11 : 10,
              showMaxLabel: true,
            },
          },
        ],
        yAxis: [
          {
            type: "value",
            gridIndex: 0,
            position: "right",
            scale: true,
            splitNumber: isLarge ? 4 : 3,
            axisLabel: {
              color: axisLabelColor,
              fontSize: isLarge ? 11 : 10,
              formatter: (v: number) => Number(v).toFixed(3),
            },
            splitLine: { lineStyle: { color: splitLineColor, type: "dashed" } },
          },
          {
            type: "value",
            gridIndex: 1,
            position: "right",
            scale: showNetFlow,
            splitNumber: 2,
            axisLabel: {
              show: isLarge || showNetFlow,
              color: axisLabelColor,
              fontSize: 10,
              formatter: (v: number) =>
                showNetFlow ? `${v > 0 ? "+" : ""}${v.toFixed(0)}亿` : `${v.toFixed(0)}`,
            },
            splitLine: { lineStyle: { color: splitLineColor, type: "dotted" } },
          },
        ],
        series: [
          {
            name: "K线",
            type: "candlestick",
            xAxisIndex: 0,
            yAxisIndex: 0,
            itemStyle: {
              color: UP_COLOR,
              color0: DOWN_COLOR,
              borderColor: UP_COLOR,
              borderColor0: DOWN_COLOR,
            },
            data: ohlc,
          },
          {
            name: "MA5",
            type: "line",
            xAxisIndex: 0,
            yAxisIndex: 0,
            symbol: "none",
            lineStyle: { color: MA_COLORS.ma5, width: 1.2 },
            data: ma5,
          },
          {
            name: "MA10",
            type: "line",
            xAxisIndex: 0,
            yAxisIndex: 0,
            symbol: "none",
            lineStyle: { color: MA_COLORS.ma10, width: 1.2 },
            data: ma10,
          },
          {
            name: "MA20",
            type: "line",
            xAxisIndex: 0,
            yAxisIndex: 0,
            symbol: "none",
            lineStyle: { color: MA_COLORS.ma20, width: 1.2 },
            data: ma20,
          },
          {
            name: "MA60",
            type: "line",
            xAxisIndex: 0,
            yAxisIndex: 0,
            symbol: "none",
            lineStyle: { color: MA_COLORS.ma60, width: 1.2 },
            data: ma60,
          },
          subSeries,
        ],
      },
      true
    );
  }, [quote, period, intradayData, klineData, dailySubPane, isLarge, isDark]);

  return (
    <div
      ref={containerRef}
      className={isLarge ? "h-[460px] w-full" : "h-[215px] w-full"}
    />
  );
};
