import { useEffect, useRef, useState } from "react";
import * as echarts from "echarts";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Button, Card, Chip, Spinner, toast } from "@heroui/react";
import { DatabaseBackup, FileBarChart2, RefreshCw, Send } from "lucide-react";
import { sentinelApi } from "../lib/api";
import { ashareTextClass, fmtSigned } from "../lib/format";

interface ShareFlowPanelProps {
  isDark: boolean;
}

const MONO_FONT =
  '"JetBrains Mono", "SF Mono", "IBM Plex Mono", ui-monospace, Menlo, monospace';

export function ShareFlowPanel({ isDark }: ShareFlowPanelProps) {
  const queryClient = useQueryClient();
  const [pushingKind, setPushingKind] = useState<"close" | "preopen" | null>(null);
  const chartElRef = useRef<HTMLDivElement | null>(null);
  const chartInstRef = useRef<echarts.ECharts | null>(null);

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
      toast.success("官方份额同步完成", {
        description: `更新 ${res.rows_saved} 条记录（上交所 ${res.sse_date || "--"} / 深交所 ${res.szse_date || "--"}）`,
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

  const handleTriggerReport = async (kind: "close" | "preopen") => {
    setPushingKind(kind);
    try {
      const res = await sentinelApi.triggerReport(kind);
      if (res.pushed) {
        toast.success(kind === "close" ? "已发送 15:10 收盘快报卡片" : "已发送 08:45 官方份额实锤卡片");
      } else {
        toast.warning(res.error || res.skipped || "未发送（请检查飞书配置）");
      }
      if (kind === "preopen") {
        void queryClient.invalidateQueries({ queryKey: ["shares-history"] });
      }
    } catch (err) {
      toast.danger("触发卡片推送失败", {
        description: err instanceof Error ? err.message : String(err),
      });
    } finally {
      setPushingKind(null);
    }
  };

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

    const upColor = isDark ? "#e5484d" : "#dc2626";
    const downColor = isDark ? "#4cc38a" : "#16a34a";
    const labelColor = isDark ? "#85858b" : "#737373";
    const splitColor = isDark ? "rgba(237, 237, 237, 0.08)" : "rgba(23, 23, 23, 0.08)";
    const tooltipBg = isDark ? "#19191b" : "#ffffff";
    const tooltipBorder = isDark ? "rgba(237, 237, 237, 0.14)" : "rgba(23, 23, 23, 0.12)";
    const tooltipText = isDark ? "#ededed" : "#171717";

    inst.setOption(
      {
        animation: false,
        backgroundColor: "transparent",
        tooltip: {
          trigger: "axis",
          confine: true,
          backgroundColor: tooltipBg,
          borderColor: tooltipBorder,
          textStyle: { color: tooltipText, fontSize: 12, fontFamily: MONO_FONT },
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
          axisLabel: { color: labelColor, fontSize: 11, fontFamily: MONO_FONT },
          axisLine: { lineStyle: { color: splitColor } },
        },
        yAxis: [
          {
            type: "value",
            name: "亿元",
            nameTextStyle: { color: labelColor, fontSize: 11 },
            axisLabel: { color: labelColor, fontFamily: MONO_FONT, fontSize: 11 },
            splitLine: { lineStyle: { color: splitColor, type: "dashed" } },
          },
          {
            type: "value",
            name: "沪深300",
            nameTextStyle: { color: labelColor, fontSize: 11 },
            scale: true,
            axisLabel: { color: labelColor, fontFamily: MONO_FONT, fontSize: 11 },
            splitLine: { show: false },
          },
        ],
        series: [
          {
            name: "每日官方净申赎(亿)",
            type: "bar",
            barMaxWidth: 18,
            itemStyle: { color: upColor },
            data: daily.map((d) => ({
              value: d.total_net_flow_yi,
              itemStyle: {
                color: d.total_net_flow_yi >= 0 ? upColor : downColor,
                borderRadius: d.total_net_flow_yi >= 0 ? [3, 3, 0, 0] : [0, 0, 3, 3],
              },
            })),
          },
          {
            name: "区间累计净流(亿)",
            type: "line",
            smooth: true,
            symbol: "none",
            lineStyle: { color: isDark ? "#60a5fa" : "#2563eb", width: 2.2 },
            data: daily.map((d) => d.cumulative_flow_yi),
          },
          {
            name: "沪深300指数",
            type: "line",
            yAxisIndex: 1,
            smooth: true,
            symbol: "none",
            lineStyle: { color: isDark ? "#e5a93c" : "#d97706", width: 2, type: "dashed" },
            data: daily.map((d) => d.hs300_close ?? null),
          },
        ],
      },
      true
    );
  }, [data, isDark]);

  const daily = data?.daily || [];
  const latestDay = daily.length ? daily[daily.length - 1] : null;
  const breakdown = data?.latest_breakdown || [];
  const total30d = latestDay?.cumulative_flow_yi ?? 0;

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
            {latestDay ? fmtSigned(latestDay.total_net_flow_yi, 2, " 亿") : "--"}
          </div>
          <div className="mt-1 text-xs text-muted">红净申购（护盘）· 绿净赎回（派发）</div>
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
          {daily.length === 0 && !isLoading ? (
            <div className="flex h-[390px] flex-col items-center justify-center gap-2 text-sm text-muted">
              <span>暂无交易所官方份额历史记录</span>
              <span className="text-xs">点击右上角「同步交易所官方份额」即可立即拉取</span>
            </div>
          ) : (
            <div ref={chartElRef} className="h-[390px] w-full" />
          )}
        </Card.Content>
      </Card>

      {/* Latest Breakdown Table */}
      <Card className="overflow-hidden rounded-xl border border-border bg-surface p-0 shadow-none">
        <Card.Header className="flex flex-row flex-wrap items-center justify-between gap-2 border-b border-border px-4 py-3">
          <span className="text-sm font-semibold text-foreground">
            最新披露日 ({data?.latest_date || "--"}) 各宽基官方份额增减明细
          </span>
          <span className="text-xs text-muted">数据源：上交所 JSON / 深交所官方全量表</span>
        </Card.Header>
        <div className="overflow-x-auto">
          <table className="w-full border-collapse text-left text-xs tabular-nums">
            <thead>
              <tr className="border-b border-border bg-surface-secondary/60 text-muted">
                <th className="px-4 py-2.5 font-medium">代码 / 名称</th>
                <th className="px-3 py-2.5 font-medium">交易所</th>
                <th className="px-3 py-2.5 font-medium">分组</th>
                <th className="px-3 py-2.5 text-right font-medium">总份额(亿份)</th>
                <th className="px-3 py-2.5 text-right font-medium">单日份额变化(万份)</th>
                <th className="px-3 py-2.5 text-right font-medium">估算净申赎(亿元)</th>
                <th className="px-3 py-2.5 text-right font-medium">当日成交(亿元)</th>
                <th className="px-3 py-2.5 text-right font-medium">涨跌幅</th>
                <th className="px-4 py-2.5 font-medium">数据来源</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border">
              {breakdown.length === 0 ? (
                <tr>
                  <td colSpan={9} className="px-4 py-8 text-center text-muted">
                    暂无最新披露日明细记录
                  </td>
                </tr>
              ) : (
                breakdown.map((r) => (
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
                    <td
                      className={`px-3 py-2.5 text-right font-mono ${ashareTextClass(r.share_change_wan)}`}
                    >
                      {fmtSigned(r.share_change_wan, 0)}
                    </td>
                    <td
                      className={`px-3 py-2.5 text-right font-mono font-semibold ${ashareTextClass(r.est_net_flow_yi)}`}
                    >
                      {fmtSigned(r.est_net_flow_yi, 2)}
                    </td>
                    <td className="px-3 py-2.5 text-right font-mono">
                      {Number(r.turnover_yi || 0).toFixed(2)}
                    </td>
                    <td
                      className={`px-3 py-2.5 text-right font-mono ${ashareTextClass(r.pct_chg)}`}
                    >
                      {fmtSigned(r.pct_chg, 2, "%")}
                    </td>
                    <td className="px-4 py-2.5 font-mono text-muted">{r.source}</td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </Card>
    </div>
  );
}
