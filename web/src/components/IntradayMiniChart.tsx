import { useEffect, useRef } from "react";
import * as echarts from "echarts";
import type {
  ChartPeriod,
  DailySubPane,
  IntradaySeries,
  KlineSeries,
  RealtimeQuote,
} from "../types/api";
import { CHART_MONO_FONT, getChartPalette } from "../lib/chartTheme";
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

interface SavedZoomRange {
  key: string;
  start: number;
  end: number;
}

export function IntradayMiniChart({
  quote,
  period,
  intradayData,
  klineData,
  dailySubPane = "volume",
  isLarge = false,
  isDark,
}: IntradayMiniChartProps) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const chartRef = useRef<echarts.ECharts | null>(null);
  const zoomKey = `${quote.code}:${period}:${dailySubPane}`;
  const activeZoomKeyRef = useRef<string>(zoomKey);
  const savedZoomRef = useRef<SavedZoomRange | null>(null);
  activeZoomKeyRef.current = zoomKey;

  useEffect(() => {
    const el = containerRef.current;
    if (!el) return;
    const chart = echarts.init(el);
    chartRef.current = chart;

    const handleDataZoom = (ev: unknown) => {
      const payload = ev as {
        start?: number;
        end?: number;
        batch?: Array<{ start?: number; end?: number }>;
      };
      const entry = payload.batch?.[0] ?? payload;
      if (typeof entry.start === "number" && typeof entry.end === "number") {
        savedZoomRef.current = {
          key: activeZoomKeyRef.current,
          start: entry.start,
          end: entry.end,
        };
      }
    };
    chart.on("datazoom", handleDataZoom);

    const ro = new ResizeObserver(() => {
      chart.resize();
    });
    ro.observe(el);

    return () => {
      chart.off("datazoom", handleDataZoom);
      ro.disconnect();
      chart.dispose();
      chartRef.current = null;
    };
  }, []);

  useEffect(() => {
    const chart = chartRef.current;
    if (!chart) return;

    const {
      upColor,
      downColor,
      vwapColor,
      maColors,
      axisLabelColor,
      splitLineColor,
      tooltipBg,
      tooltipBorder,
      tooltipText,
    } = getChartPalette(isDark);

    const resolveZoom = (defaultStart: number): { start: number; end: number } => {
      if (savedZoomRef.current && savedZoomRef.current.key === zoomKey) {
        return { start: savedZoomRef.current.start, end: savedZoomRef.current.end };
      }
      return { start: defaultStart, end: 100 };
    };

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
      const lineColor = isUp ? upColor : downColor;
      const areaTop = isUp
        ? isDark
          ? "rgba(229, 72, 77, 0.18)"
          : "rgba(220, 38, 38, 0.14)"
        : isDark
          ? "rgba(76, 195, 138, 0.18)"
          : "rgba(22, 163, 74, 0.14)";
      const areaBot = "rgba(0, 0, 0, 0)";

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
            textStyle: { color: tooltipText, fontSize: 12, fontFamily: CHART_MONO_FONT },
            formatter: (params: unknown) => {
              const arr = params as Array<{ dataIndex: number }>;
              if (!arr?.length) return "";
              const b = bars[arr[0].dataIndex];
              if (!b) return "";
              const pct = preClose > 0 ? ((b.price - preClose) / preClose) * 100 : 0;
              const pctColor = pct >= 0 ? upColor : downColor;
              return `
                <div style="font-weight:600;margin-bottom:4px">${b.hhmm}</div>
                <div>现价：${b.price.toFixed(3)} (<span style="color:${pctColor}">${fmtSigned(pct, 2, "%")}</span>)</div>
                <div>均价：<span style="color:${vwapColor}">${Number(b.vwap || b.price).toFixed(3)}</span></div>
                <div>成交：${b.amount_wan.toFixed(0)} 万 · 基线 ${b.baseline_wan.toFixed(0)} 万</div>
                <div>量比：${b.vol_ratio.toFixed(2)}x</div>
              `;
            },
          },
          legend: isLarge
            ? {
                data: ["分时价格", "均价线(VWAP)", "分钟成交额(万)", "10日同时段基线(万)"],
                textStyle: { color: axisLabelColor, fontSize: 12 },
                top: 2,
              }
            : { show: false },
          grid: isLarge
            ? [
                { left: 56, right: 56, top: 32, height: "50%" },
                { left: 56, right: 56, top: "62%", height: "21%" },
              ]
            : [
                { left: 8, right: 48, top: 8, height: "56%" },
                { left: 8, right: 48, top: "70%", height: "20%" },
              ],
          dataZoom: isLarge
            ? (() => {
                const zoom = resolveZoom(0);
                return [
                  {
                    type: "inside",
                    xAxisIndex: [0, 1],
                    start: zoom.start,
                    end: zoom.end,
                  },
                  {
                    type: "slider",
                    xAxisIndex: [0, 1],
                    start: zoom.start,
                    end: zoom.end,
                    bottom: 8,
                    height: 20,
                    borderColor: splitLineColor,
                    textStyle: { color: axisLabelColor, fontFamily: CHART_MONO_FONT },
                  },
                ];
              })()
            : [],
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
                fontFamily: CHART_MONO_FONT,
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
                fontFamily: CHART_MONO_FONT,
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
                fontFamily: CHART_MONO_FONT,
                fontSize: 10,
                formatter: (v: number) =>
                  v >= 10000 ? `${(v / 10000).toFixed(1)}亿` : `${v.toFixed(0)}`,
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
              lineStyle: { color: lineColor, width: isLarge ? 1.8 : 1.5 },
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
                        fontFamily: CHART_MONO_FONT,
                        fontSize: 10,
                      },
                      lineStyle: { color: axisLabelColor, type: "dotted", width: 1, opacity: 0.7 },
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
              lineStyle: { color: vwapColor, width: isLarge ? 1.4 : 1.15, opacity: 0.9 },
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
                      ? vwapColor
                      : upBar
                        ? isDark
                          ? "rgba(229, 72, 77, 0.58)"
                          : "rgba(220, 38, 38, 0.58)"
                        : isDark
                          ? "rgba(76, 195, 138, 0.58)"
                          : "rgba(22, 163, 74, 0.58)",
                    borderColor: isSpike ? upColor : undefined,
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
              lineStyle: { color: vwapColor, type: "dashed", width: 1.1, opacity: 0.8 },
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
            if (b.net_flow_yi === null || b.net_flow_yi === undefined) {
              return { value: null };
            }
            const val = b.net_flow_yi;
            return {
              value: val,
              itemStyle: {
                color: val >= 0 ? upColor : downColor,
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
          data: viewBars.map((b) => ({
            value: b.amount_yi,
            itemStyle: {
              color:
                b.close >= b.open
                  ? isDark
                    ? "rgba(229, 72, 77, 0.58)"
                    : "rgba(220, 38, 38, 0.58)"
                  : isDark
                    ? "rgba(76, 195, 138, 0.58)"
                    : "rgba(22, 163, 74, 0.58)",
            },
          })),
        };

    const maSeries = (
      [
        { name: "MA5", data: ma5, color: maColors.ma5 },
        { name: "MA10", data: ma10, color: maColors.ma10 },
        { name: "MA20", data: ma20, color: maColors.ma20 },
        { name: "MA60", data: ma60, color: maColors.ma60 },
      ] as const
    ).map((m) => ({
      name: m.name,
      type: "line",
      xAxisIndex: 0,
      yAxisIndex: 0,
      symbol: "none",
      smooth: false,
      lineStyle: { color: m.color, width: isLarge ? 1.3 : 1, opacity: 0.9 },
      data: m.data,
    }));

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
          textStyle: { color: tooltipText, fontSize: 12, fontFamily: CHART_MONO_FONT },
          formatter: (params: unknown) => {
            const arr = params as Array<{ dataIndex: number }>;
            if (!arr?.length) return "";
            const b = viewBars[arr[0].dataIndex];
            if (!b) return "";
            const pctColor = b.pct_chg >= 0 ? upColor : downColor;
            const flowLine =
              b.net_flow_yi !== null && b.net_flow_yi !== undefined
                ? `<div>官方净申赎：<span style="color:${
                    b.net_flow_yi >= 0 ? upColor : downColor
                  }">${fmtSigned(b.net_flow_yi, 2, " 亿")}</span></div>`
                : "";
            return `
              <div style="font-weight:600;margin-bottom:4px">${b.time}</div>
              <div>开/收：${b.open.toFixed(3)} / ${b.close.toFixed(3)} (<span style="color:${pctColor}">${fmtSigned(b.pct_chg, 2, "%")}</span>)</div>
              <div>高/低：${b.high.toFixed(3)} / ${b.low.toFixed(3)}</div>
              <div>成交额：${b.amount_yi >= 1 ? `${b.amount_yi.toFixed(2)} 亿` : `${b.amount_wan.toFixed(0)} 万`}</div>
              ${flowLine}
              <div style="margin-top:3px;font-size:11px;color:${axisLabelColor}">
                MA5:${b.ma5?.toFixed(3) ?? "--"} · MA10:${b.ma10?.toFixed(3) ?? "--"} · MA20:${b.ma20?.toFixed(3) ?? "--"} · MA60:${b.ma60?.toFixed(3) ?? "--"}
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
              textStyle: { color: axisLabelColor, fontSize: 12 },
              top: 2,
            }
          : { show: false },
        grid: isLarge
          ? [
              { left: 56, right: 56, top: 32, height: "50%" },
              { left: 56, right: 56, top: "62%", height: "21%" },
            ]
          : [
              { left: 8, right: 48, top: 8, height: "56%" },
              { left: 8, right: 48, top: "70%", height: "20%" },
            ],
        dataZoom: isLarge
          ? (() => {
              const defaultStart = Math.max(
                0,
                Math.round((1 - 80 / Math.max(1, viewBars.length)) * 100)
              );
              const zoom = resolveZoom(defaultStart);
              return [
                {
                  type: "inside",
                  xAxisIndex: [0, 1],
                  start: zoom.start,
                  end: zoom.end,
                },
                {
                  type: "slider",
                  xAxisIndex: [0, 1],
                  start: zoom.start,
                  end: zoom.end,
                  bottom: 8,
                  height: 20,
                  borderColor: splitLineColor,
                  textStyle: { color: axisLabelColor, fontFamily: CHART_MONO_FONT },
                },
              ];
            })()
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
              fontFamily: CHART_MONO_FONT,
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
              fontFamily: CHART_MONO_FONT,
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
              fontFamily: CHART_MONO_FONT,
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
              color: upColor,
              color0: downColor,
              borderColor: upColor,
              borderColor0: downColor,
            },
            data: ohlc,
          },
          ...maSeries,
          subSeries,
        ],
      },
      true
    );
  }, [quote.code, quote.pre_close, quote.pct_chg, period, intradayData, klineData, dailySubPane, isLarge, isDark, zoomKey]);

  return (
    <div
      ref={containerRef}
      className={isLarge ? "h-[464px] w-full" : "h-[224px] w-full"}
    />
  );
}
