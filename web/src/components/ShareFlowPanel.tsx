import { Fragment, useEffect, useMemo, useRef, useState } from "react";
import * as echarts from "echarts";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Button, ButtonGroup, Card, Chip, Spinner, toast } from "@heroui/react";
import {
  ArrowDown,
  ArrowUp,
  ArrowUpDown,
  ChevronDown,
  ChevronRight,
  ChevronsDownUp,
  ChevronsUpDown,
  DatabaseBackup,
  FileBarChart2,
  Layers,
  ListOrdered,
  RefreshCw,
  Send,
} from "lucide-react";
import { sentinelApi } from "../lib/api";
import { CHART_MONO_FONT, getChartPalette, toSignedBarPoint } from "../lib/chartTheme";
import { ashareTextClass, fmtSigned } from "../lib/format";
import type { DisplayGroupKey } from "../lib/groups";
import {
  DEFAULT_SHARE_SORT,
  buildGroupedShareBuckets,
  nextShareSortState,
  normalizeShareRows,
  sortShareRows,
  type NormalizedShareRow,
  type ShareSortField,
  type ShareSortState,
} from "../lib/sharesTable";
import { useTriggerReport } from "../lib/useTriggerReport";

interface ShareFlowPanelProps {
  isDark: boolean;
}

export function ShareFlowPanel({ isDark }: ShareFlowPanelProps) {
  const queryClient = useQueryClient();
  const { pushingKind, triggerReport: handleTriggerReport } = useTriggerReport();
  const chartElRef = useRef<HTMLDivElement | null>(null);
  const chartInstRef = useRef<echarts.ECharts | null>(null);
  const [viewMode, setViewMode] = useState<"grouped" | "flat">("grouped");
  const [sortState, setSortState] = useState<ShareSortState>(DEFAULT_SHARE_SORT);
  const [collapsedGroups, setCollapsedGroups] = useState<Set<DisplayGroupKey>>(() => new Set());

  const {
    data,
    isLoading,
    isFetching,
    isError,
    error,
  } = useQuery({
    queryKey: ["shares-history", 35],
    queryFn: () => sentinelApi.getSharesHistory(35),
    staleTime: 60_000,
  });

  const syncMutation = useMutation({
    mutationFn: () => sentinelApi.syncShares(5),
    onSuccess: (res) => {
      const healedText = res.prices_healed ? `，自动修补历史缺价 ${res.prices_healed} 条` : "";
      const dropReason = res.szse_dropped_reason || "";
      const dropLabel = dropReason.startsWith("after_latest_closed")
        ? "盘中未收盘或超前日期"
        : dropReason === "non_trading_day"
          ? "非交易日"
          : "日期异常";
      const dropText = dropReason
        ? `（深交所快照 ${res.szse_raw_date || "--"} ${dropLabel}已拦截）`
        : "";
      toast.success("官方份额同步完成", {
        description: `更新 ${res.rows_saved} 条记录${healedText}（上交所 ${res.sse_date || "--"} / 深交所 ${res.szse_date || "--"}）${dropText}`,
      });
      void queryClient.invalidateQueries({ queryKey: ["shares-history"] });
      void queryClient.invalidateQueries({ queryKey: ["klines-batch", "1d"] });
    },
    onError: (err) => {
      toast.danger("同步官方份额失败", {
        description: err instanceof Error ? err.message : String(err),
      });
    },
  });

  useEffect(() => {
    const el = chartElRef.current;
    if (!el) return;
    const inst = echarts.init(el);
    chartInstRef.current = inst;
    const ro = new ResizeObserver(() => inst.resize());
    ro.observe(el);
    return () => {
      ro.disconnect();
      inst.dispose();
      chartInstRef.current = null;
    };
  }, []);

  useEffect(() => {
    const inst = chartInstRef.current;
    if (!inst) return;
    const daily = data?.daily || [];

    const {
      upColor,
      downColor,
      vwapColor,
      accentBlue,
      axisLabelColor: labelColor,
      splitLineColor: splitColor,
      tooltipBg,
      tooltipBorder,
      tooltipText,
    } = getChartPalette(isDark);

    inst.setOption(
      {
        animation: false,
        backgroundColor: "transparent",
        tooltip: {
          trigger: "axis",
          confine: true,
          backgroundColor: tooltipBg,
          borderColor: tooltipBorder,
          textStyle: { color: tooltipText, fontSize: 12, fontFamily: CHART_MONO_FONT },
        },
        legend: {
          data: ["每日官方净申赎(亿)", "区间累计净流(亿)", "沪深300指数"],
          textStyle: { color: labelColor, fontSize: 12 },
          top: 4,
        },
        grid: { left: 58, right: 64, top: 44, bottom: 32 },
        xAxis: {
          type: "category",
          data: daily.map((d) => d.trade_date),
          axisLabel: { color: labelColor, fontSize: 11, fontFamily: CHART_MONO_FONT },
          axisLine: { lineStyle: { color: splitColor } },
        },
        yAxis: [
          {
            type: "value",
            name: "亿元",
            nameTextStyle: { color: labelColor, fontSize: 11 },
            axisLabel: { color: labelColor, fontFamily: CHART_MONO_FONT, fontSize: 11 },
            splitLine: { lineStyle: { color: splitColor, type: "dashed" } },
          },
          {
            type: "value",
            name: "沪深300",
            nameTextStyle: { color: labelColor, fontSize: 11 },
            scale: true,
            axisLabel: { color: labelColor, fontFamily: CHART_MONO_FONT, fontSize: 11 },
            splitLine: { show: false },
          },
        ],
        series: [
          {
            name: "每日官方净申赎(亿)",
            type: "bar",
            barMaxWidth: 18,
            itemStyle: { color: upColor },
            data: daily.map((d) => toSignedBarPoint(d.total_net_flow_yi, upColor, downColor, true)),
          },
          {
            name: "区间累计净流(亿)",
            type: "line",
            smooth: true,
            symbol: "none",
            lineStyle: { color: accentBlue, width: 2.2 },
            data: daily.map((d) => d.cumulative_flow_yi),
          },
          {
            name: "沪深300指数",
            type: "line",
            yAxisIndex: 1,
            smooth: true,
            symbol: "none",
            lineStyle: { color: vwapColor, width: 2, type: "dashed" },
            data: daily.map((d) => d.hs300_close ?? null),
          },
        ],
      },
      true
    );
    inst.resize();
  }, [data, isDark]);

  const daily = data?.daily || [];
  const latestDay =
    (data?.latest_date ? daily.find((d) => d.trade_date === data.latest_date) : null) ||
    (daily.length ? daily[daily.length - 1] : null);
  const breakdown = data?.latest_breakdown || [];
  const missingLatest = data?.missing_latest_items || [];
  const normalizedRows = useMemo(
    () => normalizeShareRows(breakdown, missingLatest),
    [breakdown, missingLatest]
  );
  const groupedBuckets = useMemo(
    () => buildGroupedShareBuckets(normalizedRows, sortState),
    [normalizedRows, sortState]
  );
  const flatRows = useMemo(
    () => sortShareRows(normalizedRows, sortState),
    [normalizedRows, sortState]
  );
  const allCollapsed =
    groupedBuckets.length > 0 &&
    groupedBuckets.every((bucket) => collapsedGroups.has(bucket.meta.key));

  const toggleGroup = (groupKey: DisplayGroupKey) => {
    setCollapsedGroups((prev) => {
      const next = new Set(prev);
      if (next.has(groupKey)) {
        next.delete(groupKey);
      } else {
        next.add(groupKey);
      }
      return next;
    });
  };

  const toggleAllGroups = () => {
    if (allCollapsed) {
      setCollapsedGroups(new Set());
    } else {
      setCollapsedGroups(new Set(groupedBuckets.map((bucket) => bucket.meta.key)));
    }
  };

  const handleSortClick = (field: ShareSortField) => {
    setSortState((prev) => nextShareSortState(prev, field));
  };

  const renderSortHeader = (
    field: ShareSortField,
    label: string,
    align: "left" | "right" = "right",
    extraClass = "px-3"
  ) => {
    const isActive = sortState.field === field;
    const ariaSort = isActive
      ? sortState.direction === "asc"
        ? "ascending"
        : "descending"
      : "none";

    return (
      <th
        aria-sort={ariaSort}
        className={`${extraClass} py-2.5 font-medium ${align === "right" ? "text-right" : "text-left"}`}
      >
        <button
          type="button"
          onClick={() => handleSortClick(field)}
          className={`inline-flex cursor-pointer items-center gap-1 transition-colors hover:text-foreground ${
            isActive ? "text-foreground" : "text-muted"
          } ${align === "right" ? "ml-auto" : ""}`}
        >
          <span>{label}</span>
          {isActive ? (
            sortState.direction === "desc" ? (
              <ArrowDown className="h-3.5 w-3.5 shrink-0 stroke-[1.75]" />
            ) : (
              <ArrowUp className="h-3.5 w-3.5 shrink-0 stroke-[1.75]" />
            )
          ) : (
            <ArrowUpDown className="h-3 w-3 shrink-0 stroke-[1.5] opacity-60" />
          )}
        </button>
      </th>
    );
  };
  const reconcileDays = [...daily]
    .filter((d) => d.intraday_est_flow_yi !== null && d.intraday_est_flow_yi !== undefined)
    .reverse();
  const total30d = (daily.length ? daily[daily.length - 1].cumulative_flow_yi : null) ?? 0;
  const hasMissingSz = missingLatest.some((m) => m.exchange === "SZ");
  const missingSummaryText = hasMissingSz
    ? `深市等 ${missingLatest.length} 只该日缺失/未更新（未混入合计）`
    : `${missingLatest.length} 只标的该日未披露（未混入合计）`;

  const formatMissingLabel = (exchange: string, withDate = false) => {
    if (exchange !== "SZ") return "当日未披露";
    const szLatest = data?.szse_latest_date;
    const anchor = data?.latest_date;
    if (szLatest && anchor && szLatest > anchor) {
      return withDate ? `深市该日缺失(最新${szLatest})` : "深市该日缺失";
    }
    return withDate ? `深市未更新(${szLatest || "暂无"})` : "深市未更新";
  };

  const renderDeltaBadge = (status?: string) => {
    if (status === "gap") {
      return (
        <Chip size="sm" color="warning" variant="soft" className="h-5 px-2 text-[11px]">
          跨日缺口
        </Chip>
      );
    }
    if (status === "no_price") {
      return (
        <Chip size="sm" color="warning" variant="soft" className="h-5 px-2 text-[11px]">
          待补收盘价
        </Chip>
      );
    }
    return (
      <Chip size="sm" variant="soft" className="h-5 px-2 text-[11px] text-muted">
        首日基准
      </Chip>
    );
  };

  const renderShareRow = (entry: NormalizedShareRow) => {
    if (entry.kind === "missing") {
      const m = entry.item;
      return (
        <tr key={`missing-${m.code}`} className="bg-surface-secondary/30 text-muted">
          <td className="px-4 py-2.5">
            <span className="font-mono font-semibold text-foreground">{m.code}</span>{" "}
            <span>{m.name}</span>
          </td>
          <td className="px-3 py-2.5 font-mono">{m.exchange}</td>
          <td className="px-3 py-2.5">
            <Chip size="sm" variant="soft" className="h-5 px-2 font-mono text-[11px]">
              {m.index_group}
            </Chip>
          </td>
          <td className="px-3 py-2.5 text-right font-mono">--</td>
          <td className="px-3 py-2.5 text-right">
            <Chip size="sm" color="warning" variant="soft" className="h-5 px-2 text-[11px]">
              {formatMissingLabel(m.exchange, false)}
            </Chip>
          </td>
          <td className="px-3 py-2.5 text-right">
            <Chip size="sm" color="warning" variant="soft" className="h-5 px-2 text-[11px]">
              {formatMissingLabel(m.exchange, true)}
            </Chip>
          </td>
          <td className="px-3 py-2.5 text-right font-mono">--</td>
          <td className="px-3 py-2.5 text-right font-mono">--</td>
          <td className="px-4 py-2.5 font-mono">待披露</td>
        </tr>
      );
    }

    const r = entry.row;
    return (
      <tr key={r.code} className="transition-colors hover:bg-surface-secondary/50">
        <td className="px-4 py-2.5">
          <span className="font-mono font-semibold text-foreground">{r.code}</span>{" "}
          <span className="text-muted">{r.name}</span>
        </td>
        <td className="px-3 py-2.5 font-mono text-muted">{r.exchange}</td>
        <td className="px-3 py-2.5">
          <Chip size="sm" variant="soft" className="h-5 px-2 font-mono text-[11px]">
            {r.index_group}
          </Chip>
        </td>
        <td className="px-3 py-2.5 text-right font-mono">
          {(r.total_shares_wan / 10000).toFixed(2)}
        </td>
        <td className={`px-3 py-2.5 text-right font-mono ${ashareTextClass(r.share_change_wan)}`}>
          {r.share_change_wan !== null && r.share_change_wan !== undefined
            ? fmtSigned(r.share_change_wan, 0)
            : renderDeltaBadge(r.delta_status)}
        </td>
        <td
          className={`px-3 py-2.5 text-right font-mono font-semibold ${ashareTextClass(r.est_net_flow_yi)}`}
        >
          {r.est_net_flow_yi !== null && r.est_net_flow_yi !== undefined
            ? fmtSigned(r.est_net_flow_yi, 2)
            : renderDeltaBadge(r.delta_status)}
        </td>
        <td className="px-3 py-2.5 text-right font-mono">
          {r.close_price > 0 ? Number(r.turnover_yi || 0).toFixed(2) : "--"}
        </td>
        <td
          className={`px-3 py-2.5 text-right font-mono ${
            r.close_price > 0 ? ashareTextClass(r.pct_chg) : "text-muted"
          }`}
        >
          {r.close_price > 0 ? fmtSigned(r.pct_chg, 2, "%") : "--"}
        </td>
        <td className="px-4 py-2.5 font-mono text-muted">{r.source}</td>
      </tr>
    );
  };

  return (
    <div className="space-y-4">
      {isError && (
        <Card className="border border-danger/30 bg-danger/5 p-4 text-sm text-danger shadow-none">
          加载官方份额历史失败：{error instanceof Error ? error.message : String(error)}
        </Card>
      )}

      {/* 4 Summary KPI Cards */}
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <Card className="rounded-xl border border-border bg-surface p-4 shadow-none">
          <div className="text-xs text-muted">最新披露交易日</div>
          <div className="mt-1.5 font-mono text-xl font-semibold text-foreground tabular-nums">
            {data?.latest_date || "--"}
          </div>
          <div className="mt-1 text-xs text-muted">
            已收录近 {daily.length} 个交易日官方披露
          </div>
        </Card>

        <Card className="rounded-xl border border-border bg-surface p-4 shadow-none">
          <div className="text-xs text-muted">最新单日官方净申赎</div>
          <div
            className={`mt-1.5 font-mono text-xl font-semibold tabular-nums ${ashareTextClass(latestDay?.total_net_flow_yi)}`}
          >
            {latestDay && latestDay.total_net_flow_yi !== null
              ? fmtSigned(latestDay.total_net_flow_yi, 2, " 亿")
              : latestDay
                ? "待前值/缺口"
                : "--"}
          </div>
          <div className="mt-1 text-xs text-muted">
            {latestDay &&
            latestDay.intraday_est_flow_yi !== null &&
            latestDay.intraday_est_flow_yi !== undefined
              ? latestDay.flow_est_diff_yi !== null &&
                latestDay.flow_est_diff_yi !== undefined &&
                latestDay.flow_direction_match !== null &&
                latestDay.flow_direction_match !== undefined
                ? `盘中估算 ${fmtSigned(latestDay.intraday_est_flow_yi, 2, "亿")} · 差值 ${fmtSigned(latestDay.flow_est_diff_yi, 2, "亿")}（${latestDay.flow_direction_match ? "方向一致" : "方向偏离"}）`
                : `盘中估算 ${fmtSigned(latestDay.intraday_est_flow_yi, 2, "亿")}（官方待实锤）`
              : missingLatest.length > 0
                ? missingSummaryText
                : "红净申购（护盘）· 绿净赎回（派发）"}
          </div>
        </Card>

        <Card className="rounded-xl border border-border bg-surface p-4 shadow-none">
          <div className="text-xs text-muted">区间累计净流（近30日）</div>
          <div
            className={`mt-1.5 font-mono text-xl font-semibold tabular-nums ${ashareTextClass(total30d)}`}
          >
            {daily.length ? fmtSigned(total30d, 2, " 亿") : "--"}
          </div>
          <div className="mt-1 text-xs text-muted">核心宽基池累计估算真金白银净流</div>
        </Card>

        <Card className="rounded-xl border border-border bg-surface p-4 shadow-none">
          <div className="text-xs text-muted">最新日全池成交额</div>
          <div className="mt-1.5 font-mono text-xl font-semibold text-foreground tabular-nums">
            {latestDay ? `${latestDay.total_turnover_yi.toFixed(2)} 亿` : "--"}
          </div>
          <div className="mt-1 text-xs text-muted tabular-nums">
            沪深300：{latestDay?.hs300_close ? Number(latestDay.hs300_close).toFixed(2) : "--"}{" "}
            {latestDay?.hs300_pct !== undefined && latestDay?.hs300_pct !== null && (
              <span className={ashareTextClass(latestDay.hs300_pct)}>
                ({fmtSigned(latestDay.hs300_pct, 2, "%")})
              </span>
            )}
          </div>
        </Card>
      </div>

      {/* Main Dual-Axis Chart Card */}
      <Card className="overflow-hidden rounded-xl border border-border bg-surface p-0 shadow-none">
        <Card.Header className="flex flex-row flex-wrap items-center justify-between gap-3 border-b border-border px-4 py-3">
          <div className="flex items-center gap-2">
            <FileBarChart2 className="h-4 w-4 stroke-[1.75] text-foreground" />
            <span className="text-sm font-semibold text-foreground">
              近 30 日官方净申赎金额（亿元）与沪深300指数叠加复盘
            </span>
            {(isLoading || isFetching) && <Spinner size="sm" />}
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <Button
              size="sm"
              variant="outline"
              className="h-8 rounded-lg px-3 text-xs"
              isDisabled={syncMutation.isPending}
              onPress={() => syncMutation.mutate()}
            >
              <DatabaseBackup
                className={`h-3.5 w-3.5 stroke-[1.5] ${syncMutation.isPending ? "animate-pulse" : ""}`}
              />
              <span>{syncMutation.isPending ? "同步中..." : "同步交易所官方份额"}</span>
            </Button>
            <Button
              size="sm"
              variant="secondary"
              className="h-8 rounded-lg px-3 text-xs"
              isDisabled={pushingKind !== null}
              onPress={() => {
                void handleTriggerReport("close");
              }}
            >
              <Send className="h-3.5 w-3.5 stroke-[1.5]" />
              <span>{pushingKind === "close" ? "发送中..." : "试发 15:10 快报"}</span>
            </Button>
            <Button
              size="sm"
              variant="primary"
              className="h-8 rounded-lg px-3 text-xs font-medium"
              isDisabled={pushingKind !== null}
              onPress={() => {
                void handleTriggerReport("preopen");
              }}
            >
              <RefreshCw
                className={`h-3.5 w-3.5 stroke-[1.5] ${pushingKind === "preopen" ? "animate-spin" : ""}`}
              />
              <span>{pushingKind === "preopen" ? "发送中..." : "试发 08:45 实锤卡"}</span>
            </Button>
          </div>
        </Card.Header>
        <Card.Content className="p-2">
          <div className="relative h-[390px] w-full">
            <div ref={chartElRef} className="h-full w-full" />
            {daily.length === 0 && !isLoading && (
              <div className="absolute inset-0 flex flex-col items-center justify-center gap-2 bg-surface text-sm text-muted">
                <span>暂无交易所官方份额历史记录</span>
                <span className="text-xs">点击右上角「同步交易所官方份额」即可立即拉取</span>
              </div>
            )}
          </div>
        </Card.Content>
      </Card>

      {/* Intraday Estimate vs Official Reconciliation Table */}
      {reconcileDays.length > 0 && (
        <Card className="overflow-hidden rounded-xl border border-border bg-surface p-0 shadow-none">
          <Card.Header className="flex flex-row flex-wrap items-center justify-between gap-2 border-b border-border px-4 py-3">
            <span className="text-sm font-semibold text-foreground">
              盘中估算净流（估）vs 交易所官方实锤偏差复盘
            </span>
            <span className="text-xs text-muted">
              偏差 = 官方实锤 − 盘中估算；同正/同负或均在 ±5 亿平稳区间内为方向吻合
            </span>
          </Card.Header>
          <div className="overflow-x-auto">
            <table className="w-full border-collapse text-left text-xs tabular-nums">
              <thead>
                <tr className="border-b border-border bg-surface-secondary/60 text-muted">
                  <th className="px-4 py-2.5 font-medium">交易日</th>
                  <th className="px-3 py-2.5 text-right font-medium">盘中估算净流(估)</th>
                  <th className="px-3 py-2.5 text-right font-medium">交易所官方实锤</th>
                  <th className="px-3 py-2.5 text-right font-medium">金额偏差(官方-估)</th>
                  <th className="px-4 py-2.5 font-medium">方向吻合度</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border">
                {reconcileDays.map((d) => (
                  <tr
                    key={d.trade_date}
                    className="transition-colors hover:bg-surface-secondary/50"
                  >
                    <td className="px-4 py-2.5 font-mono font-medium text-foreground">
                      {d.trade_date}
                    </td>
                    <td
                      className={`px-3 py-2.5 text-right font-mono ${ashareTextClass(d.intraday_est_flow_yi)}`}
                    >
                      {fmtSigned(d.intraday_est_flow_yi, 2, " 亿")}
                    </td>
                    <td
                      className={`px-3 py-2.5 text-right font-mono font-semibold ${ashareTextClass(d.total_net_flow_yi)}`}
                    >
                      {d.total_net_flow_yi !== null
                        ? fmtSigned(d.total_net_flow_yi, 2, " 亿")
                        : "--"}
                    </td>
                    <td
                      className={`px-3 py-2.5 text-right font-mono ${ashareTextClass(d.flow_est_diff_yi)}`}
                    >
                      {d.flow_est_diff_yi !== null && d.flow_est_diff_yi !== undefined
                        ? fmtSigned(d.flow_est_diff_yi, 2, " 亿")
                        : "--"}
                    </td>
                    <td className="px-4 py-2.5">
                      {d.flow_direction_match === true ? (
                        <Chip size="sm" color="success" variant="soft" className="h-5 px-2 text-[11px]">
                          方向一致
                        </Chip>
                      ) : d.flow_direction_match === false ? (
                        <Chip size="sm" color="warning" variant="soft" className="h-5 px-2 text-[11px]">
                          方向偏离
                        </Chip>
                      ) : (
                        <span className="text-muted">待实锤</span>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Card>
      )}

      {/* Latest Breakdown Table */}
      <Card className="overflow-hidden rounded-xl border border-border bg-surface p-0 shadow-none">
        <Card.Header className="flex flex-row flex-wrap items-center justify-between gap-2 border-b border-border px-4 py-3">
          <div>
            <span className="text-sm font-semibold text-foreground">
              最新披露日 ({data?.latest_date || "--"}) 各宽基官方份额增减明细
            </span>
            <p className="text-xs text-muted">
              数据源：上交所 JSON / 深交所官方全量表 · 点击列头可三态排序（默认按估算净申赎降序）
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            {viewMode === "grouped" && groupedBuckets.length > 0 && (
              <Button
                size="sm"
                variant="outline"
                className="h-8 rounded-lg px-3 text-xs text-muted hover:text-foreground"
                onPress={toggleAllGroups}
              >
                {allCollapsed ? (
                  <ChevronsUpDown className="h-3.5 w-3.5 stroke-[1.5]" />
                ) : (
                  <ChevronsDownUp className="h-3.5 w-3.5 stroke-[1.5]" />
                )}
                <span>{allCollapsed ? "全部展开" : "全部收起"}</span>
              </Button>
            )}
            <ButtonGroup size="sm" variant="outline">
              <Button
                size="sm"
                variant={viewMode === "grouped" ? "primary" : "outline"}
                className="h-8 px-3 text-xs font-medium"
                onPress={() => setViewMode("grouped")}
              >
                <Layers className="h-3.5 w-3.5 stroke-[1.5]" />
                <span>按分组</span>
              </Button>
              <Button
                size="sm"
                variant={viewMode === "flat" ? "primary" : "outline"}
                className="h-8 px-3 text-xs font-medium"
                onPress={() => setViewMode("flat")}
              >
                <ListOrdered className="h-3.5 w-3.5 stroke-[1.5]" />
                <span>全表排行</span>
              </Button>
            </ButtonGroup>
          </div>
        </Card.Header>
        <div className="overflow-x-auto">
          <table className="w-full border-collapse text-left text-xs tabular-nums">
            <thead>
              <tr className="border-b border-border bg-surface-secondary/60 text-muted">
                {renderSortHeader("code", "代码 / 名称", "left", "px-4")}
                <th className="px-3 py-2.5 font-medium">交易所</th>
                <th className="px-3 py-2.5 font-medium">分组</th>
                {renderSortHeader("total_shares_wan", "总份额(亿份)")}
                {renderSortHeader("share_change_wan", "单日份额变化(万份)")}
                {renderSortHeader("est_net_flow_yi", "估算净申赎(亿元)")}
                {renderSortHeader("turnover_yi", "当日成交(亿元)")}
                {renderSortHeader("pct_chg", "涨跌幅")}
                <th className="px-4 py-2.5 font-medium">数据来源</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border">
              {normalizedRows.length === 0 ? (
                <tr>
                  <td colSpan={9} className="px-4 py-8 text-center text-muted">
                    暂无最新披露日明细记录
                  </td>
                </tr>
              ) : viewMode === "flat" ? (
                flatRows.map((entry) => renderShareRow(entry))
              ) : (
                groupedBuckets.map((bucket) => {
                  const isCollapsed = collapsedGroups.has(bucket.meta.key);
                  const totalCount = bucket.presentCount + bucket.missingCount;
                  return (
                    <Fragment key={bucket.meta.key}>
                      <tr className="bg-surface-secondary/50 transition-colors hover:bg-surface-secondary/80">
                        <td colSpan={3} className="px-4 py-2">
                          <button
                            type="button"
                            aria-expanded={!isCollapsed}
                            onClick={() => toggleGroup(bucket.meta.key)}
                            className="flex w-full cursor-pointer items-center gap-2 text-left"
                          >
                            {isCollapsed ? (
                              <ChevronRight className="h-3.5 w-3.5 shrink-0 stroke-[1.75] text-muted" />
                            ) : (
                              <ChevronDown className="h-3.5 w-3.5 shrink-0 stroke-[1.75] text-muted" />
                            )}
                            <span className="text-xs font-semibold text-foreground">
                              {bucket.meta.label}
                            </span>
                            <span className="rounded bg-surface px-1.5 py-0.5 font-mono text-[11px] text-muted">
                              {bucket.meta.key}
                            </span>
                            <span className="font-mono text-[11px] text-muted">
                              {totalCount} 只
                            </span>
                            {bucket.missingCount > 0 && (
                              <Chip
                                size="sm"
                                color="warning"
                                variant="soft"
                                className="h-5 px-2 text-[10px]"
                              >
                                {bucket.missingCount} 只待披露
                              </Chip>
                            )}
                          </button>
                        </td>
                        <td className="px-3 py-2 text-right font-mono font-medium text-foreground">
                          {bucket.totalSharesYi !== null ? bucket.totalSharesYi.toFixed(2) : "--"}
                        </td>
                        <td className="px-3 py-2 text-right font-mono text-muted">--</td>
                        <td
                          className={`px-3 py-2 text-right font-mono font-semibold ${
                            bucket.estNetFlowYi !== null
                              ? ashareTextClass(bucket.estNetFlowYi)
                              : "text-muted"
                          }`}
                        >
                          {bucket.estNetFlowYi !== null ? fmtSigned(bucket.estNetFlowYi, 2) : "--"}
                        </td>
                        <td className="px-3 py-2 text-right font-mono font-medium text-foreground">
                          {bucket.turnoverYi !== null ? bucket.turnoverYi.toFixed(2) : "--"}
                        </td>
                        <td className="px-3 py-2 text-right font-mono text-muted">--</td>
                        <td className="px-4 py-2 text-[11px] text-muted">组小计</td>
                      </tr>
                      {!isCollapsed && bucket.rows.map((entry) => renderShareRow(entry))}
                    </Fragment>
                  );
                })
              )}
            </tbody>
          </table>
        </div>
      </Card>
    </div>
  );
}
