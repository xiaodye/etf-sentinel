import React, { useEffect, useRef, useState } from "react";
import * as echarts from "echarts";
import {
  addToast,
  Button,
  Card,
  CardBody,
  CardHeader,
  Chip,
  Spinner,
  Table,
  TableBody,
  TableCell,
  TableColumn,
  TableHeader,
  TableRow,
} from "@heroui/react";
import { DatabaseBackup, FileBarChart2, RefreshCw, Send } from "lucide-react";
import { sentinelApi } from "../lib/api";
import type { SharesHistoryResponse } from "../types/api";
import { ashareTextClass, fmtSigned } from "../lib/format";

interface ShareFlowPanelProps {
  isDark: boolean;
}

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
    const labelColor = isDark ? "#94a3b8" : "#64748b";
    const splitColor = isDark ? "rgba(148,163,184,0.12)" : "rgba(100,116,139,0.15)";

    inst.setOption({
      backgroundColor: "transparent",
      tooltip: {
        trigger: "axis",
        backgroundColor: isDark ? "rgba(15,23,42,0.95)" : "rgba(255,255,255,0.96)",
        borderColor: isDark ? "#334155" : "#e2e8f0",
        textStyle: { color: isDark ? "#f1f5f9" : "#0f172a", fontSize: 12 },
      },
      legend: {
        data: ["每日官方净申赎(亿)", "区间累计净流(亿)", "沪深300指数"],
        textStyle: { color: labelColor },
        top: 4,
      },
      grid: { left: 58, right: 64, top: 42, bottom: 32 },
      xAxis: {
        type: "category",
        data: daily.map((d) => d.trade_date),
        axisLabel: { color: labelColor, fontSize: 11 },
        axisLine: { lineStyle: { color: splitColor } },
      },
      yAxis: [
        {
          type: "value",
          name: "亿元",
          axisLabel: { color: labelColor },
          splitLine: { lineStyle: { color: splitColor } },
        },
        {
          type: "value",
          name: "沪深300",
          scale: true,
          axisLabel: { color: labelColor },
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
              color: d.total_net_flow_yi >= 0 ? "#ef4444" : "#10b981",
              borderRadius: d.total_net_flow_yi >= 0 ? [4, 4, 0, 0] : [0, 0, 4, 4],
            },
          })),
        },
        {
          name: "区间累计净流(亿)",
          type: "line",
          smooth: true,
          symbol: "none",
          lineStyle: { color: "#3b82f6", width: 2.2 },
          data: daily.map((d) => d.cumulative_flow_yi),
        },
        {
          name: "沪深300指数",
          type: "line",
          yAxisIndex: 1,
          smooth: true,
          symbol: "none",
          lineStyle: { color: "#f59e0b", width: 2, type: "dashed" },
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
          description: kind === "close" ? "15:10 收盘快报已送达单聊" : "08:45 官方份额实锤卡片已送达单聊",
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
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <Card className="border border-default-200/80" shadow="sm">
          <CardBody className="p-4">
            <span className="text-xs text-default-400">最新交易所披露日</span>
            <span className="mt-1 font-mono text-2xl font-bold">{data?.latest_date || "--"}</span>
          </CardBody>
        </Card>
        <Card className="border border-default-200/80" shadow="sm">
          <CardBody className="p-4 tabular-nums">
            <span className="text-xs text-default-400">最新单日估算净申赎</span>
            <span
              className={`mt-1 text-2xl font-extrabold ${ashareTextClass(latest?.total_net_flow_yi)}`}
            >
              {latest ? fmtSigned(latest.total_net_flow_yi, 2, " 亿") : "--"}
            </span>
          </CardBody>
        </Card>
        <Card className="border border-default-200/80" shadow="sm">
          <CardBody className="p-4 tabular-nums">
            <span className="text-xs text-default-400">近 5 个交易日累计</span>
            <span className={`mt-1 text-2xl font-extrabold ${ashareTextClass(sum5)}`}>
              {fmtSigned(sum5, 2, " 亿")}
            </span>
          </CardBody>
        </Card>
        <Card className="border border-default-200/80" shadow="sm">
          <CardBody className="p-4 tabular-nums">
            <span className="text-xs text-default-400">近 {daily.length} 个交易日累计</span>
            <span className={`mt-1 text-2xl font-extrabold ${ashareTextClass(sumAll)}`}>
              {fmtSigned(sumAll, 2, " 亿")}
            </span>
          </CardBody>
        </Card>
      </div>

      {/* Main Chart Card */}
      <Card className="border border-default-200/80" shadow="sm">
        <CardHeader className="flex flex-wrap items-center justify-between gap-3 border-b border-divider px-4 py-3">
          <div className="flex items-center gap-2">
            <FileBarChart2 className="h-4 w-4 text-primary" />
            <span className="text-sm font-bold">
              近 30 日官方净申赎金额（亿元）与沪深300指数叠加复盘
            </span>
            {loading && <Spinner size="sm" />}
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <Button
              size="sm"
              variant="bordered"
              isLoading={syncing}
              startContent={!syncing ? <DatabaseBackup className="h-3.5 w-3.5" /> : undefined}
              onPress={handleSync}
            >
              同步交易所官方份额
            </Button>
            <Button
              size="sm"
              variant="flat"
              isLoading={pushingKind === "close"}
              startContent={pushingKind !== "close" ? <Send className="h-3.5 w-3.5" /> : undefined}
              onPress={() => handleTriggerReport("close")}
            >
              试发 15:10 快报
            </Button>
            <Button
              size="sm"
              color="primary"
              variant="shadow"
              isLoading={pushingKind === "preopen"}
              startContent={
                pushingKind !== "preopen" ? <RefreshCw className="h-3.5 w-3.5" /> : undefined
              }
              onPress={() => handleTriggerReport("preopen")}
            >
              试发 08:45 实锤卡
            </Button>
          </div>
        </CardHeader>
        <CardBody className="p-2">
          <div ref={chartElRef} className="h-[390px] w-full" />
        </CardBody>
      </Card>

      {/* Breakdown Table */}
      <Card className="border border-default-200/80" shadow="sm">
        <CardHeader className="flex items-center justify-between border-b border-divider px-4 py-3">
          <span className="text-sm font-bold">
            最新披露日 ({data?.latest_date || "--"}) 各宽基官方份额增减明细
          </span>
          <span className="text-xs text-default-400">数据源：上交所 JSON / 深交所官方全量表</span>
        </CardHeader>
        <CardBody className="p-0 overflow-x-auto">
          <Table
            aria-label="官方份额明细"
            removeWrapper
            classNames={{
              th: "bg-default-100/70 text-default-500 text-xs",
              td: "py-2.5 text-xs tabular-nums",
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
                    <span className="font-mono font-bold">{r.code}</span>{" "}
                    <span className="text-default-500">{r.name}</span>
                  </TableCell>
                  <TableCell>{r.exchange}</TableCell>
                  <TableCell>
                    <Chip size="sm" variant="flat" className="h-5 text-[10px]">
                      {r.index_group}
                    </Chip>
                  </TableCell>
                  <TableCell>{(r.total_shares_wan / 10000).toFixed(2)}</TableCell>
                  <TableCell className={ashareTextClass(r.share_change_wan)}>
                    {fmtSigned(r.share_change_wan, 0)}
                  </TableCell>
                  <TableCell className={`font-bold ${ashareTextClass(r.est_net_flow_yi)}`}>
                    {fmtSigned(r.est_net_flow_yi, 2)}
                  </TableCell>
                  <TableCell>{Number(r.turnover_yi || 0).toFixed(2)}</TableCell>
                  <TableCell className={ashareTextClass(r.pct_chg)}>
                    {fmtSigned(r.pct_chg, 2, "%")}
                  </TableCell>
                  <TableCell className="text-default-400">{r.source}</TableCell>
                </TableRow>
              )}
            </TableBody>
          </Table>
        </CardBody>
      </Card>
    </div>
  );
};
