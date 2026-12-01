import React, { useMemo, useState } from "react";
import {
  Button,
  ButtonGroup,
  Card,
  CardBody,
  CardFooter,
  CardHeader,
  Select,
  SelectItem,
  Spinner,
  Table,
  TableBody,
  TableCell,
  TableColumn,
  TableHeader,
  TableRow,
  Tooltip,
} from "@heroui/react";
import { ArrowUpDown, Expand, LayoutGrid, List } from "lucide-react";
import type {
  ChartPeriod,
  DailySubPane,
  IntradaySeries,
  KlineSeries,
  RealtimeQuote,
} from "../types/api";
import { ashareTextClass, fmtSigned, formatAlertBadge } from "../lib/format";
import { IntradayMiniChart } from "./IntradayMiniChart";

export const PERIOD_OPTIONS: Array<{ key: ChartPeriod; label: string }> = [
  { key: "intraday", label: "分时" },
  { key: "5m", label: "5分" },
  { key: "15m", label: "15分" },
  { key: "60m", label: "60分" },
  { key: "1d", label: "日K" },
  { key: "1w", label: "周K" },
];

interface EtfGridWallProps {
  quotes: RealtimeQuote[];
  period: ChartPeriod;
  onChangePeriod: (p: ChartPeriod) => void;
  dailySubPane: DailySubPane;
  onChangeDailySubPane: (s: DailySubPane) => void;
  klineLoading: boolean;
  intradayMap: Record<string, IntradaySeries>;
  klineMap: Record<string, KlineSeries>;
  selectedGroup: string;
  onSelectGroup: (g: string) => void;
  onOpenDetail: (code: string) => void;
  isDark: boolean;
}

type SortKey = "default" | "vol_ratio_5m" | "amount" | "pct_chg" | "rel_premium_pct";

export const EtfGridWall: React.FC<EtfGridWallProps> = ({
  quotes,
  period,
  onChangePeriod,
  dailySubPane,
  onChangeDailySubPane,
  klineLoading,
  intradayMap,
  klineMap,
  selectedGroup,
  onSelectGroup,
  onOpenDetail,
  isDark,
}) => {
  const [viewMode, setViewMode] = useState<"grid" | "table">(
    () => (localStorage.getItem("etf_view_mode") as "grid" | "table") || "grid"
  );
  const [cols, setCols] = useState<"auto" | "2" | "3" | "4">(
    () => (localStorage.getItem("etf_grid_cols") as "auto" | "2" | "3" | "4") || "auto"
  );
  const [sortBy, setSortBy] = useState<SortKey>("default");

  const changeView = (m: "grid" | "table") => {
    setViewMode(m);
    localStorage.setItem("etf_view_mode", m);
  };

  const changeCols = (c: "auto" | "2" | "3" | "4") => {
    setCols(c);
    localStorage.setItem("etf_grid_cols", c);
  };

  const filteredQuotes = useMemo(() => {
    const base =
      selectedGroup === "ALL"
        ? quotes
        : quotes.filter((q) => q.index_group === selectedGroup);

    if (sortBy === "default") return base;
    return [...base].sort((a, b) => Number(b[sortBy] || 0) - Number(a[sortBy] || 0));
  }, [quotes, selectedGroup, sortBy]);

  const sampleDate = useMemo(() => {
    for (const q of quotes) {
      const d = intradayMap[q.code]?.trade_date;
      if (d) return d;
    }
    return "";
  }, [quotes, intradayMap]);

  const gridColsClass = {
    auto: "grid-cols-1 md:grid-cols-2 xl:grid-cols-3 2xl:grid-cols-4",
    "2": "grid-cols-1 lg:grid-cols-2",
    "3": "grid-cols-1 md:grid-cols-2 xl:grid-cols-3",
    "4": "grid-cols-1 md:grid-cols-2 xl:grid-cols-4",
  }[cols];

  /** 平盘静默、共振点亮：仅异动或强共振渲染语义状态文案 */
  const renderSignalText = (q: RealtimeQuote) => {
    if (q.signal_level === "NORMAL") return null;
    const label = formatAlertBadge(q.signal_level, q.signal_direction);
    if (q.signal_level === "STRONG") {
      const colorCls =
        q.signal_direction === "SELL"
          ? "text-[#16a34a] dark:text-[#4cc38a]"
          : "text-[#dc2626] dark:text-[#e5484d]";
      return <span className={`font-mono text-xs font-medium ${colorCls}`}>{label}</span>;
    }
    return (
      <span className="font-mono text-xs font-medium text-[#d97706] dark:text-[#e5a93c]">
        {label}
      </span>
    );
  };

  return (
    <div className="space-y-4">
      {/* Monochrome Toolbar */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-3">
          <ButtonGroup size="sm" variant="bordered">
            {PERIOD_OPTIONS.map((opt) => (
              <Button
                key={opt.key}
                color={period === opt.key ? "primary" : "default"}
                variant={period === opt.key ? "solid" : "bordered"}
                className="h-8 min-w-12 border-divider px-3 text-xs font-medium shadow-none"
                onPress={() => onChangePeriod(opt.key)}
              >
                {opt.label}
              </Button>
            ))}
          </ButtonGroup>

          {period === "1d" && (
            <ButtonGroup size="sm" variant="bordered">
              <Button
                color={dailySubPane === "volume" ? "primary" : "default"}
                variant={dailySubPane === "volume" ? "solid" : "bordered"}
                className="h-8 border-divider px-3 text-xs font-medium shadow-none"
                onPress={() => onChangeDailySubPane("volume")}
              >
                成交额
              </Button>
              <Button
                color={dailySubPane === "net_flow" ? "primary" : "default"}
                variant={dailySubPane === "net_flow" ? "solid" : "bordered"}
                className="h-8 border-divider px-3 text-xs font-medium shadow-none"
                onPress={() => onChangeDailySubPane("net_flow")}
              >
                官方净申赎(亿)
              </Button>
            </ButtonGroup>
          )}

          {klineLoading && <Spinner size="sm" color="default" />}

          {selectedGroup !== "ALL" && (
            <Button
              size="sm"
              variant="bordered"
              className="h-8 rounded-lg border-divider px-3 text-xs text-default-500"
              onPress={() => onSelectGroup("ALL")}
            >
              清除分组 ({selectedGroup})
            </Button>
          )}

          <span className="hidden 2xl:inline text-xs text-default-400">
            {period === "intraday"
              ? `${sampleDate ? `${sampleDate} · ` : ""}上窗格 价格/均价VWAP · 下窗格 成交量/10日基线`
              : "前复权 · 橙 MA5 / 灰 MA20"}
          </span>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <Select
            aria-label="排序方式"
            size="sm"
            variant="bordered"
            className="w-40"
            classNames={{
              trigger: "h-8 min-h-8 rounded-lg border-divider bg-content1 shadow-none",
              value: "text-xs",
            }}
            startContent={<ArrowUpDown className="h-4 w-4 stroke-[1.5] text-default-400" />}
            selectedKeys={[sortBy]}
            onSelectionChange={(keys) => {
              const v = Array.from(keys)[0] as SortKey;
              if (v) setSortBy(v);
            }}
          >
            <SelectItem key="default">默认权重排序</SelectItem>
            <SelectItem key="vol_ratio_5m">按 5m 量比降序</SelectItem>
            <SelectItem key="amount">按全天成交额</SelectItem>
            <SelectItem key="pct_chg">按涨跌幅排序</SelectItem>
            <SelectItem key="rel_premium_pct">按相对溢价排序</SelectItem>
          </Select>

          {viewMode === "grid" && (
            <ButtonGroup size="sm" variant="bordered">
              {(["auto", "2", "3", "4"] as const).map((c) => (
                <Button
                  key={c}
                  color={cols === c ? "primary" : "default"}
                  variant={cols === c ? "solid" : "bordered"}
                  className="h-8 min-w-12 border-divider px-3 text-xs font-medium shadow-none"
                  onPress={() => changeCols(c)}
                >
                  {c === "auto" ? "自适应" : `${c}列`}
                </Button>
              ))}
            </ButtonGroup>
          )}

          <ButtonGroup size="sm" variant="bordered">
            <Button
              color={viewMode === "grid" ? "primary" : "default"}
              variant={viewMode === "grid" ? "solid" : "bordered"}
              className="h-8 border-divider px-3 text-xs font-medium shadow-none"
              startContent={<LayoutGrid className="h-4 w-4 stroke-[1.5]" />}
              onPress={() => changeView("grid")}
            >
              图表墙
            </Button>
            <Button
              color={viewMode === "table" ? "primary" : "default"}
              variant={viewMode === "table" ? "solid" : "bordered"}
              className="h-8 border-divider px-3 text-xs font-medium shadow-none"
              startContent={<List className="h-4 w-4 stroke-[1.5]" />}
              onPress={() => changeView("table")}
            >
              列表
            </Button>
          </ButtonGroup>
        </div>
      </div>

      {/* GRID WALL */}
      {viewMode === "grid" ? (
        <div className={`grid gap-4 ${gridColsClass}`}>
          {filteredQuotes.map((q) => {
            const amtYi = (q.amount || 0) / 1e8;
            const mainYi = (q.main_net_inflow || 0) / 1e8;
            const kBars = klineMap[q.code]?.bars;
            const lastK = kBars?.length ? kBars[kBars.length - 1] : null;

            let borderCls = "border-divider hover:border-foreground/25";
            if (q.signal_level === "STRONG") {
              borderCls =
                q.signal_direction === "SELL"
                  ? "border-divider border-l-2 border-l-[#16a34a] dark:border-l-[#4cc38a]"
                  : "border-divider border-l-2 border-l-[#dc2626] dark:border-l-[#e5484d]";
            } else if (q.signal_level === "WARN") {
              borderCls =
                "border-divider border-l-2 border-l-[#d97706] dark:border-l-[#e5a93c]";
            }

            return (
              <Card
                key={q.code}
                shadow="none"
                className={`rounded-xl border bg-content1 transition-colors duration-150 ${borderCls}`}
              >
                <CardHeader className="flex items-start justify-between gap-2 px-4 pb-2 pt-3">
                  <div className="min-w-0">
                    <div className="flex items-center gap-2">
                      <span className="font-mono text-sm font-medium text-foreground">
                        {q.code}
                      </span>
                      <span className="font-mono text-xs text-default-400">
                        {q.index_group} · {q.exchange}
                      </span>
                    </div>
                    <p className="mt-1 truncate text-xs text-default-500">{q.name}</p>
                  </div>

                  <div className="flex shrink-0 items-center gap-2">
                    {renderSignalText(q)}
                    <Tooltip content="放大查看多周期明细">
                      <Button
                        isIconOnly
                        size="sm"
                        variant="light"
                        className="h-7 w-7 min-w-7 rounded-md text-default-400 hover:text-foreground"
                        onPress={() => onOpenDetail(q.code)}
                      >
                        <Expand className="h-4 w-4 stroke-[1.5]" />
                      </Button>
                    </Tooltip>
                  </div>
                </CardHeader>

                <CardBody className="gap-1 px-4 py-0">
                  <div className="flex items-baseline justify-between tabular-nums">
                    <div className="flex items-baseline gap-2">
                      <span
                        className={`font-mono text-xl font-medium ${ashareTextClass(q.pct_chg)}`}
                      >
                        {Number(q.price || 0).toFixed(3)}
                      </span>
                      <span
                        className={`font-mono text-sm font-medium ${ashareTextClass(q.pct_chg)}`}
                      >
                        {fmtSigned(q.pct_chg, 2, "%")}
                      </span>
                    </div>
                    <div className="text-xs text-default-400">
                      相对基准{" "}
                      <span
                        className={`font-mono font-medium ${ashareTextClass(q.rel_premium_pct)}`}
                      >
                        {fmtSigned(q.rel_premium_pct, 2, "%")}
                      </span>
                    </div>
                  </div>

                  {period !== "intraday" && lastK ? (
                    <div className="flex flex-wrap items-center gap-3 font-mono text-xs tabular-nums text-default-400">
                      <span className="text-[#d97706] dark:text-[#e5a93c]">
                        MA5 {lastK.ma5?.toFixed(3) ?? "--"}
                      </span>
                      <span>MA20 {lastK.ma20?.toFixed(3) ?? "--"}</span>
                    </div>
                  ) : (
                    <div className="flex items-center justify-between font-mono text-xs tabular-nums text-default-400">
                      <span>
                        均价{" "}
                        <span className="text-[#d97706] dark:text-[#e5a93c]">
                          {intradayMap[q.code]?.bars?.slice(-1)[0]?.vwap?.toFixed(3) ||
                            q.price.toFixed(3)}
                        </span>
                      </span>
                      <span>昨收 {q.pre_close.toFixed(3)}</span>
                    </div>
                  )}

                  <div
                    className="cursor-pointer"
                    onClick={() => onOpenDetail(q.code)}
                    title="点击放大查看详情与缩放"
                  >
                    <IntradayMiniChart
                      quote={q}
                      period={period}
                      intradayData={intradayMap[q.code]}
                      klineData={klineMap[q.code]}
                      dailySubPane={dailySubPane}
                      isDark={isDark}
                    />
                  </div>
                </CardBody>

                <CardFooter className="grid grid-cols-3 gap-2 border-t border-divider bg-content2/40 px-4 py-3 text-xs tabular-nums">
                  <div>
                    <div className="text-default-400">5m 量比 / 成交</div>
                    <div className="mt-1 font-mono font-medium text-foreground">
                      <span
                        className={
                          q.vol_ratio_5m >= 3
                            ? "text-[#dc2626] dark:text-[#e5484d]"
                            : q.vol_ratio_5m >= 2
                            ? "text-[#d97706] dark:text-[#e5a93c]"
                            : ""
                        }
                      >
                        {Number(q.vol_ratio_5m || 0).toFixed(2)}x
                      </span>{" "}
                      / {Number(q.amount_5m_wan || 0).toFixed(0)}万
                    </div>
                  </div>
                  <div>
                    <div className="text-default-400">成交 / 主力(亿)</div>
                    <div className="mt-1 font-mono font-medium text-foreground">
                      {amtYi.toFixed(2)} /{" "}
                      <span className={ashareTextClass(mainYi)}>{fmtSigned(mainYi, 2)}</span>
                    </div>
                  </div>
                  <div>
                    <div className="text-default-400">五档买 / 卖(万)</div>
                    <div className="mt-1 font-mono font-medium">
                      <span className="text-[#dc2626] dark:text-[#e5484d]">
                        {Number(q.bid5_amount_wan || 0).toFixed(0)}
                      </span>{" "}
                      /{" "}
                      <span className="text-[#16a34a] dark:text-[#4cc38a]">
                        {Number(q.ask5_amount_wan || 0).toFixed(0)}
                      </span>
                    </div>
                  </div>
                </CardFooter>
              </Card>
            );
          })}
        </div>
      ) : (
        /* TABLE VIEW */
        <Card className="rounded-xl border border-divider bg-content1" shadow="none">
          <CardBody className="overflow-x-auto p-0">
            <Table
              aria-label="核心宽基实时列表"
              removeWrapper
              selectionMode="single"
              onRowAction={(key) => onOpenDetail(String(key))}
              classNames={{
                th: "bg-content2/60 text-default-400 text-xs font-medium",
                td: "py-3 text-xs tabular-nums",
              }}
            >
              <TableHeader>
                <TableColumn>代码 / 名称</TableColumn>
                <TableColumn>分组</TableColumn>
                <TableColumn align="end">现价</TableColumn>
                <TableColumn align="end">涨跌幅</TableColumn>
                <TableColumn align="end">相对溢价</TableColumn>
                <TableColumn align="end">5m成交(万)</TableColumn>
                <TableColumn align="end">5m量比</TableColumn>
                <TableColumn align="end">全天成交(亿)</TableColumn>
                <TableColumn align="end">主力净流(亿)</TableColumn>
                <TableColumn align="end">五档买/卖(万)</TableColumn>
                <TableColumn>信号状态</TableColumn>
              </TableHeader>
              <TableBody items={filteredQuotes} emptyContent="暂无监控标的">
                {(q) => {
                  const amtYi = (q.amount || 0) / 1e8;
                  const mainYi = (q.main_net_inflow || 0) / 1e8;
                  return (
                    <TableRow key={q.code} className="cursor-pointer hover:bg-content2/60">
                      <TableCell>
                        <div className="flex items-center gap-2">
                          <span className="font-mono font-medium text-foreground">{q.code}</span>
                          <span className="text-default-500">{q.name}</span>
                        </div>
                      </TableCell>
                      <TableCell className="font-mono text-default-400">{q.index_group}</TableCell>
                      <TableCell className="font-mono font-medium">{q.price.toFixed(3)}</TableCell>
                      <TableCell className={`font-mono font-medium ${ashareTextClass(q.pct_chg)}`}>
                        {fmtSigned(q.pct_chg, 2, "%")}
                      </TableCell>
                      <TableCell className={`font-mono ${ashareTextClass(q.rel_premium_pct)}`}>
                        {fmtSigned(q.rel_premium_pct, 2, "%")}
                      </TableCell>
                      <TableCell className="font-mono">{q.amount_5m_wan.toFixed(0)}</TableCell>
                      <TableCell
                        className={`font-mono font-medium ${
                          q.vol_ratio_5m >= 3
                            ? "text-[#dc2626] dark:text-[#e5484d]"
                            : q.vol_ratio_5m >= 2
                            ? "text-[#d97706] dark:text-[#e5a93c]"
                            : ""
                        }`}
                      >
                        {q.vol_ratio_5m.toFixed(2)}x
                      </TableCell>
                      <TableCell className="font-mono">{amtYi.toFixed(2)}</TableCell>
                      <TableCell className={`font-mono font-medium ${ashareTextClass(mainYi)}`}>
                        {fmtSigned(mainYi, 2)}
                      </TableCell>
                      <TableCell className="font-mono">
                        <span className="text-[#dc2626] dark:text-[#e5484d]">
                          {q.bid5_amount_wan.toFixed(0)}
                        </span>{" "}
                        /{" "}
                        <span className="text-[#16a34a] dark:text-[#4cc38a]">
                          {q.ask5_amount_wan.toFixed(0)}
                        </span>
                      </TableCell>
                      <TableCell>
                        {renderSignalText(q) || (
                          <span className="text-xs text-default-400">平稳</span>
                        )}
                      </TableCell>
                    </TableRow>
                  );
                }}
              </TableBody>
            </Table>
          </CardBody>
        </Card>
      )}
    </div>
  );
};
