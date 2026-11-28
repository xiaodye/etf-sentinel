import React, { useMemo, useState } from "react";
import {
  Button,
  ButtonGroup,
  Card,
  CardBody,
  CardFooter,
  CardHeader,
  Chip,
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
import {
  ArrowUpDown,
  Expand,
  LayoutGrid,
  List,
  TrendingDown,
  TrendingUp,
} from "lucide-react";
import type {
  ChartPeriod,
  DailySubPane,
  IntradaySeries,
  KlineSeries,
  RealtimeQuote,
} from "../types/api";
import { ashareTextClass, fmtSigned } from "../lib/format";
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

  const renderSignalBadge = (q: RealtimeQuote) => {
    if (q.signal_level === "STRONG") {
      return q.signal_direction === "SELL" ? (
        <Chip
          size="sm"
          color="success"
          variant="flat"
          startContent={<TrendingDown className="ml-1 h-3 w-3" />}
          className="h-5 text-[11px] font-semibold"
        >
          强·派发
        </Chip>
      ) : (
        <Chip
          size="sm"
          color="danger"
          variant="solid"
          startContent={<TrendingUp className="ml-1 h-3 w-3" />}
          className="h-5 text-[11px] font-semibold"
        >
          强·护盘
        </Chip>
      );
    }
    if (q.signal_level === "WARN") {
      return (
        <Chip size="sm" color="warning" variant="flat" className="h-5 text-[11px] font-medium">
          异动·{q.signal_direction}
        </Chip>
      );
    }
    return (
      <Chip size="sm" variant="flat" className="h-5 text-[11px] text-default-500">
        平稳
      </Chip>
    );
  };

  return (
    <div className="space-y-3">
      {/* Toolbar */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-2.5">
          {/* 全局周期联动切换组 */}
          <ButtonGroup size="sm" variant="bordered">
            {PERIOD_OPTIONS.map((opt) => (
              <Button
                key={opt.key}
                color={period === opt.key ? "primary" : "default"}
                variant={period === opt.key ? "solid" : "bordered"}
                className="min-w-12 px-2.5 text-xs font-semibold"
                onPress={() => onChangePeriod(opt.key)}
              >
                {opt.label}
              </Button>
            ))}
          </ButtonGroup>

          {/* 日K专属副图切换：成交额 vs 官方净申赎资金柱 */}
          {period === "1d" && (
            <ButtonGroup size="sm" variant="flat">
              <Button
                color={dailySubPane === "volume" ? "secondary" : "default"}
                variant={dailySubPane === "volume" ? "flat" : "bordered"}
                className="px-2.5 text-xs"
                onPress={() => onChangeDailySubPane("volume")}
              >
                副图: 成交额
              </Button>
              <Button
                color={dailySubPane === "net_flow" ? "danger" : "default"}
                variant={dailySubPane === "net_flow" ? "flat" : "bordered"}
                className="px-2.5 text-xs font-semibold"
                onPress={() => onChangeDailySubPane("net_flow")}
              >
                副图: 官方净申赎(亿)
              </Button>
            </ButtonGroup>
          )}

          {klineLoading && <Spinner size="sm" />}

          {selectedGroup !== "ALL" && (
            <Button
              size="sm"
              variant="light"
              color="primary"
              className="h-7 px-2 text-xs"
              onPress={() => onSelectGroup("ALL")}
            >
              清除分组 ({selectedGroup})
            </Button>
          )}

          <span className="hidden 2xl:inline text-xs text-default-400">
            {period === "intraday" ? (
              <>
                {sampleDate ? `${sampleDate} · ` : ""}
                上窗格: 价格+黄线VWAP · 下窗格: 红绿量柱+橙虚线10日基线
              </>
            ) : (
              <>
                前复权 · <span className="text-amber-500">MA5</span> /{" "}
                <span className="text-blue-500">MA10</span> /{" "}
                <span className="text-purple-500">MA20</span> /{" "}
                <span className="text-teal-500">MA60</span>
              </>
            )}
          </span>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <Select
            aria-label="排序方式"
            size="sm"
            variant="bordered"
            className="w-40"
            startContent={<ArrowUpDown className="h-3.5 w-3.5 text-default-400" />}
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
                  variant={cols === c ? "flat" : "bordered"}
                  className="min-w-12 px-2.5 text-xs"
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
              variant={viewMode === "grid" ? "flat" : "bordered"}
              startContent={<LayoutGrid className="h-3.5 w-3.5" />}
              onPress={() => changeView("grid")}
            >
              图表墙
            </Button>
            <Button
              color={viewMode === "table" ? "primary" : "default"}
              variant={viewMode === "table" ? "flat" : "bordered"}
              startContent={<List className="h-3.5 w-3.5" />}
              onPress={() => changeView("table")}
            >
              列表
            </Button>
          </ButtonGroup>
        </div>
      </div>

      {/* GRID WALL */}
      {viewMode === "grid" ? (
        <div className={`grid gap-3.5 ${gridColsClass}`}>
          {filteredQuotes.map((q) => {
            const amtYi = (q.amount || 0) / 1e8;
            const mainYi = (q.main_net_inflow || 0) / 1e8;
            const kBars = klineMap[q.code]?.bars;
            const lastK = kBars?.length ? kBars[kBars.length - 1] : null;

            let borderCls = "border-default-200/80 hover:border-default-400";
            if (q.signal_level === "STRONG") {
              borderCls =
                q.signal_direction === "SELL"
                  ? "border-emerald-500 shadow-lg shadow-emerald-500/15"
                  : "border-rose-500 shadow-lg shadow-rose-500/15";
            } else if (q.signal_level === "WARN") {
              borderCls = "border-amber-500/80 shadow-md shadow-amber-500/10";
            }

            return (
              <Card
                key={q.code}
                className={`border bg-content1/95 transition-all ${borderCls}`}
                shadow="sm"
              >
                <CardHeader className="flex items-start justify-between gap-2 px-3.5 pb-1 pt-3">
                  <div className="min-w-0">
                    <div className="flex items-center gap-1.5">
                      <span className="font-mono text-sm font-bold">{q.code}</span>
                      <Chip size="sm" variant="flat" className="h-4 px-1.5 text-[10px]">
                        {q.index_group}
                      </Chip>
                      <span className="text-[10px] text-default-400">{q.exchange}</span>
                    </div>
                    <p className="truncate text-xs text-default-500 mt-0.5">{q.name}</p>
                  </div>

                  <div className="flex items-center gap-1.5 shrink-0">
                    {renderSignalBadge(q)}
                    <Tooltip content="放大查看多周期高清 K 线与滚轮缩放">
                      <Button
                        isIconOnly
                        size="sm"
                        variant="light"
                        className="h-6 w-6 min-w-6 text-default-400 hover:text-foreground"
                        onPress={() => onOpenDetail(q.code)}
                      >
                        <Expand className="h-3.5 w-3.5" />
                      </Button>
                    </Tooltip>
                  </div>
                </CardHeader>

                <CardBody className="gap-1 px-3.5 py-0">
                  <div className="flex items-baseline justify-between tabular-nums">
                    <div className="flex items-baseline gap-2">
                      <span className={`text-xl font-extrabold ${ashareTextClass(q.pct_chg)}`}>
                        {Number(q.price || 0).toFixed(3)}
                      </span>
                      <span className={`text-sm font-bold ${ashareTextClass(q.pct_chg)}`}>
                        {fmtSigned(q.pct_chg, 2, "%")}
                      </span>
                    </div>
                    <div className="text-xs text-default-500">
                      相对基准{" "}
                      <span className={`font-semibold ${ashareTextClass(q.rel_premium_pct)}`}>
                        {fmtSigned(q.rel_premium_pct, 2, "%")}
                      </span>
                    </div>
                  </div>

                  {/* K线模式下展示实时 MA 数值条；分时模式下展示 VWAP 均价提示 */}
                  {period !== "intraday" && lastK ? (
                    <div className="flex flex-wrap items-center gap-2 text-[10px] tabular-nums">
                      <span className="text-amber-500">MA5:{lastK.ma5?.toFixed(3) ?? "--"}</span>
                      <span className="text-blue-500">MA10:{lastK.ma10?.toFixed(3) ?? "--"}</span>
                      <span className="text-purple-500">MA20:{lastK.ma20?.toFixed(3) ?? "--"}</span>
                      <span className="text-teal-500">MA60:{lastK.ma60?.toFixed(3) ?? "--"}</span>
                    </div>
                  ) : (
                    <div className="flex items-center justify-between text-[10px] text-default-400 tabular-nums">
                      <span>
                        均价(VWAP):{" "}
                        <b className="text-amber-500">
                          {intradayMap[q.code]?.bars?.slice(-1)[0]?.vwap?.toFixed(3) ||
                            q.price.toFixed(3)}
                        </b>
                      </span>
                      <span>昨收: {q.pre_close.toFixed(3)}</span>
                    </div>
                  )}

                  {/* 双窗格独立主副图 */}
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

                <CardFooter className="grid grid-cols-3 gap-2 border-t border-divider bg-default-50/50 px-3.5 py-2 text-[11px] tabular-nums">
                  <div>
                    <div className="text-default-400">5m 量比 / 成交</div>
                    <div className="font-semibold">
                      <span
                        className={
                          q.vol_ratio_5m >= 3
                            ? "text-rose-500 font-bold"
                            : q.vol_ratio_5m >= 2
                            ? "text-amber-500"
                            : ""
                        }
                      >
                        {Number(q.vol_ratio_5m || 0).toFixed(2)}x
                      </span>{" "}
                      / {Number(q.amount_5m_wan || 0).toFixed(0)}万
                    </div>
                  </div>
                  <div>
                    <div className="text-default-400">全天成交 / 主力</div>
                    <div className="font-semibold">
                      {amtYi.toFixed(1)}亿 /{" "}
                      <span className={ashareTextClass(mainYi)}>{fmtSigned(mainYi, 1)}</span>
                    </div>
                  </div>
                  <div>
                    <div className="text-default-400">五档托 / 压(万)</div>
                    <div className="font-semibold">
                      <span className="text-rose-500">
                        {Number(q.bid5_amount_wan || 0).toFixed(0)}
                      </span>{" "}
                      /{" "}
                      <span className="text-emerald-500">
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
        <Card className="border border-default-200/80" shadow="sm">
          <CardBody className="p-0 overflow-x-auto">
            <Table
              aria-label="核心宽基实时列表"
              removeWrapper
              selectionMode="single"
              onRowAction={(key) => onOpenDetail(String(key))}
              classNames={{
                th: "bg-default-100/70 text-default-500 text-xs",
                td: "py-2.5 text-xs tabular-nums",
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
                    <TableRow key={q.code} className="cursor-pointer hover:bg-default-100/60">
                      <TableCell>
                        <div className="flex items-center gap-2">
                          <span className="font-mono font-bold">{q.code}</span>
                          <span className="text-default-500">{q.name}</span>
                        </div>
                      </TableCell>
                      <TableCell>
                        <Chip size="sm" variant="flat" className="h-5 text-[10px]">
                          {q.index_group}
                        </Chip>
                      </TableCell>
                      <TableCell className="font-semibold">{q.price.toFixed(3)}</TableCell>
                      <TableCell className={`font-bold ${ashareTextClass(q.pct_chg)}`}>
                        {fmtSigned(q.pct_chg, 2, "%")}
                      </TableCell>
                      <TableCell className={ashareTextClass(q.rel_premium_pct)}>
                        {fmtSigned(q.rel_premium_pct, 2, "%")}
                      </TableCell>
                      <TableCell>{q.amount_5m_wan.toFixed(0)}</TableCell>
                      <TableCell
                        className={
                          q.vol_ratio_5m >= 3
                            ? "font-bold text-rose-500"
                            : q.vol_ratio_5m >= 2
                            ? "font-semibold text-amber-500"
                            : ""
                        }
                      >
                        {q.vol_ratio_5m.toFixed(2)}x
                      </TableCell>
                      <TableCell>{amtYi.toFixed(2)}</TableCell>
                      <TableCell className={ashareTextClass(mainYi)}>
                        {fmtSigned(mainYi, 2)}
                      </TableCell>
                      <TableCell>
                        <span className="text-rose-500">{q.bid5_amount_wan.toFixed(0)}</span> /{" "}
                        <span className="text-emerald-500">{q.ask5_amount_wan.toFixed(0)}</span>
                      </TableCell>
                      <TableCell>{renderSignalBadge(q)}</TableCell>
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
