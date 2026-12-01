import React, { useEffect, useRef, useState } from "react";
import * as echarts from "echarts";
import {
  addToast,
  Button,
  Card,
  CardBody,
  CardHeader,
  Spinner,
  Table,
  TableBody,
  TableCell,
  TableColumn,
  TableHeader,
  TableRow,
} from "@heroui/react";
import { DatabaseBackup, RefreshCw, Send } from "lucide-react";
import { sentinelApi } from "../lib/api";
import type { SharesHistoryResponse } from "../types/api";
import { ashareTextClass, fmtSigned } from "../lib/format";

interface ShareFlowPanelProps {
  isDark: boolean;
}

const MONO_FONT =
  '"JetBrains Mono", "SF Mono", "IBM Plex Mono", ui-monospace, Menlo, monospace';

export const ShareFlowPanel: React.FC<ShareFlowPanelProps> = ({ isDark }) => {
  const [data, setData] = useState<SharesHistoryResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [syncing, setSyncing] = useState(false);
  const [pushingKind, setPushingKind] = useState<string | null>(null);

  const chartElRef = useRef<HTMLDivElement | null>(null);
  const chartInstRef = useRef<echarts.ECharts | null>(null);

  const loadData = async () => {
    setLoading(true);
    try {
      const res = await sentinelApi.getSharesHistory(35);
      setData(res);
    } catch (e: unknown) {
      addToast({
        title: "加载份额历史失败",
        description: e instanceof Error ? e.message : String(e),
        color: "danger",
      });
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadData();
  }, []);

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
    if (!inst || !data) return;
    const daily = data.daily || [];

    const upColor = isDark ? "#e5484d" : "#dc2626";
    const downColor = isDark ? "#4cc38a" : "#16a34a";
    const cumColor = isDark ? "#ededed" : "#171717";
    const idxColor = isDark ? "#e5a93c" : "#d97706";
    const labelColor = isDark ? "#85858b" : "#737373";
    const splitColor = isDark
      ? "rgba(237, 237, 237, 0.07)"
      : "rgba(23, 23, 23, 0.08)";
    const tooltipBg = isDark ? "#19191b" : "#ffffff";
    const tooltipBorder = isDark
      ? "rgba(237, 237, 237, 0.14)"
      : "rgba(23, 23, 23, 0.12)";
    const tooltipText = isDark ? "#ededed" : "#171717";

    inst.setOption({
      backgroundColor: "transparent",
      tooltip: {
        trigger: "axis",
        backgroundColor: tooltipBg,
        borderColor: tooltipBorder,
        textStyle: { color: tooltipText, fontSize: 12, fontFamily: MONO_FONT },
      },
      legend: {
        data: ["每日官方净申赎(亿)", "区间累计净流(亿)", "沪深300指数"],
        textStyle: { color: labelColor, fontSize: 12 },
        top: 4,
      },
      grid: { left: 56, right: 64, top: 44, bottom: 32 },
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
          axisLabel: { color: labelColor, fontSize: 11, fontFamily: MONO_FONT },
          splitLine: { lineStyle: { color: splitColor } },
        },
        {
          type: "value",
          name: "沪深300",
          nameTextStyle: { color: labelColor, fontSize: 11 },
          scale: true,
          axisLabel: { color: labelColor, fontSize: 11, fontFamily: MONO_FONT },
          splitLine: { show: false },
        },
      ],
      series: [
        {
          name: "每日官方净申赎(亿)",
          type: "bar",
          barMaxWidth: 18,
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
          lineStyle: { color: cumColor, width: 2 },
          data: daily.map((d) => d.cumulative_flow_yi),
        },
        {
          name: "沪深300指数",
          type: "line",
          yAxisIndex: 1,
          smooth: true,
          symbol: "none",
          lineStyle: { color: idxColor, width: 1.8, type: "dashed" },
          data: daily.map((d) => d.hs300_close),
        },
      ],
    });
  }, [data, isDark]);

  const handleSync = async () => {
    setSyncing(true);
    try {
      const res = await sentinelApi.syncShares(5);
      addToast({
        title: "官方份额同步完成",
        description: `更新 ${res.rows_saved} 条记录（上交所 ${res.sse_date} / 深交所 ${res.szse_date}）`,
        color: "success",
      });
      await loadData();
    } catch (e: unknown) {
      addToast({
        title: "同步失败",
        description: e instanceof Error ? e.message : String(e),
        color: "danger",
      });
    } finally {
      setSyncing(false);
    }
  };

  const handleTriggerReport = async (kind: "close" | "preopen") => {
    setPushingKind(kind);
    try {
      const res = await sentinelApi.triggerReport(kind);
      if (res.pushed) {
        addToast({
          title: "飞书复盘卡片已发送",
          description:
            kind === "close"
              ? "15:10 收盘快报已送达单聊"
              : "08:45 官方份额实锤卡片已送达单聊",
          color: "success",
        });
      } else {
        addToast({
          title: "未发送成功",
          description: res.error || res.skipped || "请检查飞书机器人配置",
          color: "warning",
        });
      }
    } catch (e: unknown) {
      addToast({
        title: "推送请求异常",
        description: e instanceof Error ? e.message : String(e),
        color: "danger",
      });
    } finally {
      setPushingKind(null);
    }
  };

  const daily = data?.daily || [];
  const latest = daily[daily.length - 1];
  const sum5 = daily.slice(-5).reduce((a, b) => a + (b.total_net_flow_yi || 0), 0);
  const sumAll = daily.reduce((a, b) => a + (b.total_net_flow_yi || 0), 0);
  const breakdown = [...(data?.latest_breakdown || [])].sort(
    (a, b) => Math.abs(b.est_net_flow_yi) - Math.abs(a.est_net_flow_yi)
  );

  return (
    <div className="space-y-4">
      {/* KPI Cards */}
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <Card className="rounded-xl border border-divider bg-content1" shadow="none">
          <CardBody className="gap-1 p-4">
            <span className="text-xs text-default-400">最新交易所披露日</span>
            <span className="font-mono text-2xl font-medium text-foreground">
              {data?.latest_date || "--"}
            </span>
            <span className="text-xs text-default-400">上交所 / 深交所官方对齐</span>
          </CardBody>
        </Card>
        <Card className="rounded-xl border border-divider bg-content1" shadow="none">
          <CardBody className="gap-1 p-4 tabular-nums">
            <span className="text-xs text-default-400">单日估算净申赎</span>
            <span
              className={`font-mono text-2xl font-medium ${ashareTextClass(
                latest?.total_net_flow_yi
              )}`}
            >
              {latest ? fmtSigned(latest.total_net_flow_yi, 2, " 亿") : "--"}
            </span>
            <span className="text-xs text-default-400">核心池 11 只官方披露合计</span>
          </CardBody>
        </Card>
        <Card className="rounded-xl border border-divider bg-content1" shadow="none">
          <CardBody className="gap-1 p-4 tabular-nums">
            <span className="text-xs text-default-400">近 5 个交易日累计</span>
            <span className={`font-mono text-2xl font-medium ${ashareTextClass(sum5)}`}>
              {fmtSigned(sum5, 2, " 亿")}
            </span>
            <span className="text-xs text-default-400">周度资金净流向</span>
          </CardBody>
        </Card>
        <Card className="rounded-xl border border-divider bg-content1" shadow="none">
          <CardBody className="gap-1 p-4 tabular-nums">
            <span className="text-xs text-default-400">近 {daily.length} 日区间累计</span>
            <span className={`font-mono text-2xl font-medium ${ashareTextClass(sumAll)}`}>
              {fmtSigned(sumAll, 2, " 亿")}
            </span>
            <span className="text-xs text-default-400">区间增量统计</span>
          </CardBody>
        </Card>
      </div>

      {/* Main Chart Card */}
      <Card className="rounded-xl border border-divider bg-content1" shadow="none">
        <CardHeader className="flex flex-wrap items-center justify-between gap-3 border-b border-divider px-6 py-4">
          <div className="flex items-center gap-2">
            <span className="text-sm font-medium text-foreground">
              近 30 日官方净申赎金额（亿元）与沪深300指数叠加
            </span>
            {loading && <Spinner size="sm" color="default" />}
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <Button
              size="sm"
              variant="bordered"
              className="h-8 rounded-lg border-divider text-xs"
              isLoading={syncing}
              startContent={
                !syncing ? (
                  <DatabaseBackup className="h-4 w-4 stroke-[1.5] text-default-500" />
                ) : undefined
              }
              onPress={handleSync}
            >
              同步交易所官方份额
            </Button>
            <Button
              size="sm"
              variant="bordered"
              className="h-8 rounded-lg border-divider text-xs"
              isLoading={pushingKind === "close"}
              startContent={
                pushingKind !== "close" ? (
                  <Send className="h-4 w-4 stroke-[1.5] text-default-500" />
                ) : undefined
              }
              onPress={() => handleTriggerReport("close")}
            >
              试发 15:10 快报
            </Button>
            <Button
              size="sm"
              color="primary"
              variant="solid"
              className="h-8 rounded-lg text-xs font-medium shadow-none"
              isLoading={pushingKind === "preopen"}
              startContent={
                pushingKind !== "preopen" ? <RefreshCw className="h-4 w-4 stroke-[1.5]" /> : undefined
              }
              onPress={() => handleTriggerReport("preopen")}
            >
              试发 08:45 实锤卡
            </Button>
          </div>
        </CardHeader>
        <CardBody className="p-2">
          <div ref={chartElRef} className="h-[384px] w-full" />
        </CardBody>
      </Card>

      {/* Breakdown Table */}
      <Card className="rounded-xl border border-divider bg-content1" shadow="none">
        <CardHeader className="flex items-center justify-between border-b border-divider px-6 py-4">
          <span className="text-sm font-medium text-foreground">
            最新披露日 ({data?.latest_date || "--"}) 各宽基官方份额增减明细
          </span>
          <span className="text-xs text-default-400">上交所 JSON / 深交所官方全量表</span>
        </CardHeader>
        <CardBody className="overflow-x-auto p-0">
          <Table
            aria-label="官方份额明细"
            removeWrapper
            classNames={{
              th: "bg-content2/60 text-default-400 text-xs font-medium",
              td: "py-3 text-xs tabular-nums",
            }}
          >
            <TableHeader>
              <TableColumn>代码 / 名称</TableColumn>
              <TableColumn>交易所</TableColumn>
              <TableColumn>分组</TableColumn>
              <TableColumn align="end">总份额(亿份)</TableColumn>
              <TableColumn align="end">单日份额变化(万份)</TableColumn>
              <TableColumn align="end">估算净申赎(亿元)</TableColumn>
              <TableColumn align="end">当日成交(亿元)</TableColumn>
              <TableColumn align="end">涨跌幅</TableColumn>
              <TableColumn>数据来源</TableColumn>
            </TableHeader>
            <TableBody items={breakdown} emptyContent="暂无份额记录">
              {(r) => (
                <TableRow key={r.code}>
                  <TableCell>
                    <span className="font-mono font-medium text-foreground">{r.code}</span>{" "}
                    <span className="text-default-500">{r.name}</span>
                  </TableCell>
                  <TableCell className="font-mono text-default-400">{r.exchange}</TableCell>
                  <TableCell className="font-mono text-default-400">{r.index_group}</TableCell>
                  <TableCell className="font-mono">
                    {(r.total_shares_wan / 10000).toFixed(2)}
                  </TableCell>
                  <TableCell className={`font-mono ${ashareTextClass(r.share_change_wan)}`}>
                    {fmtSigned(r.share_change_wan, 0)}
                  </TableCell>
                  <TableCell className={`font-mono font-medium ${ashareTextClass(r.est_net_flow_yi)}`}>
                    {fmtSigned(r.est_net_flow_yi, 2)}
                  </TableCell>
                  <TableCell className="font-mono">{Number(r.turnover_yi || 0).toFixed(2)}</TableCell>
                  <TableCell className={`font-mono ${ashareTextClass(r.pct_chg)}`}>
                    {fmtSigned(r.pct_chg, 2, "%")}
                  </TableCell>
                  <TableCell className="font-mono text-default-400">{r.source}</TableCell>
                </TableRow>
              )}
            </TableBody>
          </Table>
        </CardBody>
      </Card>
    </div>
  );
};
