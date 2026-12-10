import { useEffect, useMemo, useState } from "react";
import { Button, ButtonGroup, Card, ListBox, Select, Spinner, Tooltip } from "@heroui/react";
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

const SORT_OPTIONS: Array<{ id: SortKey; label: string }> = [
  { id: "default", label: "默认权重排序" },
  { id: "vol_ratio_5m", label: "按 5m 量比降序" },
  { id: "amount", label: "按全天成交额" },
  { id: "pct_chg", label: "按涨跌幅排序" },
  { id: "rel_premium_pct", label: "按相对溢价排序" },
];

export function EtfGridWall({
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
}: EtfGridWallProps) {
  const [viewMode, setViewMode] = useState<"grid" | "table">("grid");
  const [cols, setCols] = useState<"auto" | "2" | "3" | "4">("auto");
  const [sortBy, setSortBy] = useState<SortKey>("default");

  useEffect(() => {
    const savedView = window.localStorage.getItem("etf_view_mode");
    if (savedView === "grid" || savedView === "table") setViewMode(savedView);
    const savedCols = window.localStorage.getItem("etf_grid_cols");
    if (savedCols === "auto" || savedCols === "2" || savedCols === "3" || savedCols === "4") {
      setCols(savedCols);
    }
  }, []);

  const changeView = (m: "grid" | "table") => {
    setViewMode(m);
    window.localStorage.setItem("etf_view_mode", m);
  };

  const changeCols = (c: "auto" | "2" | "3" | "4") => {
    setCols(c);
    window.localStorage.setItem("etf_grid_cols", c);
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
      {/* Toolbar */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-2.5">
          <ButtonGroup size="sm" variant="outline">
            {PERIOD_OPTIONS.map((opt) => (
              <Button
                key={opt.key}
                size="sm"
                variant={period === opt.key ? "primary" : "outline"}
                className="h-8 min-w-12 px-3 text-xs font-medium"
                onPress={() => onChangePeriod(opt.key)}
              >
                {opt.label}
              </Button>
            ))}
          </ButtonGroup>

          {period === "1d" && (
            <ButtonGroup size="sm" variant="outline">
              <Button
                size="sm"
                variant={dailySubPane === "volume" ? "primary" : "outline"}
                className="h-8 px-3 text-xs font-medium"
                onPress={() => onChangeDailySubPane("volume")}
              >
                成交额
              </Button>
              <Button
                size="sm"
                variant={dailySubPane === "net_flow" ? "primary" : "outline"}
                className="h-8 px-3 text-xs font-medium"
                onPress={() => onChangeDailySubPane("net_flow")}
              >
                官方净申赎(亿)
              </Button>
            </ButtonGroup>
          )}

          {klineLoading && <Spinner size="sm" />}

          {selectedGroup !== "ALL" && (
            <Button
              size="sm"
              variant="outline"
              className="h-8 rounded-lg px-3 text-xs text-muted"
              onPress={() => onSelectGroup("ALL")}
            >
              清除分组 ({selectedGroup})
            </Button>
          )}

          <span className="hidden 2xl:inline text-xs text-muted">
            {period === "intraday"
              ? `${sampleDate ? `${sampleDate} · ` : ""}上窗格 价格/VWAP/昨收 · 下窗格 成交额/≥3x金色爆量/10日基线`
              : period === "1d" && dailySubPane === "net_flow"
                ? "前复权日K · MA5/10/20/60 · 下窗格 交易所官方每日净申赎(亿元)"
                : "前复权 K 线 · 橙 MA5 / 灰 MA10 / 浅灰 MA20 / 蓝 MA60"}
          </span>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <Select
            aria-label="排序方式"
            className="w-40"
            value={sortBy}
            onChange={(key) => {
              if (key) setSortBy(String(key) as SortKey);
            }}
          >
            <Select.Trigger className="h-8 min-h-8 rounded-lg border border-border bg-surface px-2.5 text-xs">
              <div className="flex items-center gap-1.5">
                <ArrowUpDown className="h-3.5 w-3.5 shrink-0 stroke-[1.5] text-muted" />
                <Select.Value className="text-xs" />
              </div>
              <Select.Indicator />
            </Select.Trigger>
            <Select.Popover>
              <ListBox>
                {SORT_OPTIONS.map((opt) => (
                  <ListBox.Item key={opt.id} id={opt.id} textValue={opt.label}>
                    {opt.label}
                  </ListBox.Item>
                ))}
              </ListBox>
            </Select.Popover>
          </Select>

          {viewMode === "grid" && (
            <ButtonGroup size="sm" variant="outline">
              {(["auto", "2", "3", "4"] as const).map((c) => (
                <Button
                  key={c}
                  size="sm"
                  variant={cols === c ? "primary" : "outline"}
                  className="h-8 min-w-11 px-2.5 text-xs font-medium"
                  onPress={() => changeCols(c)}
                >
                  {c === "auto" ? "自适应" : `${c}列`}
                </Button>
              ))}
            </ButtonGroup>
          )}

          <ButtonGroup size="sm" variant="outline">
            <Button
              size="sm"
              variant={viewMode === "grid" ? "primary" : "outline"}
              className="h-8 px-3 text-xs font-medium"
              onPress={() => changeView("grid")}
            >
              <LayoutGrid className="h-3.5 w-3.5 stroke-[1.5]" />
              <span>图表墙</span>
            </Button>
            <Button
              size="sm"
              variant={viewMode === "table" ? "primary" : "outline"}
              className="h-8 px-3 text-xs font-medium"
              onPress={() => changeView("table")}
            >
              <List className="h-3.5 w-3.5 stroke-[1.5]" />
              <span>列表</span>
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

            let borderCls = "border-border hover:border-foreground/30";
            if (q.signal_level === "STRONG") {
              borderCls =
                q.signal_direction === "SELL"
                  ? "border-border border-l-2 border-l-[#16a34a] dark:border-l-[#4cc38a]"
                  : "border-border border-l-2 border-l-[#dc2626] dark:border-l-[#e5484d]";
            } else if (q.signal_level === "WARN") {
              borderCls =
                "border-border border-l-2 border-l-[#d97706] dark:border-l-[#e5a93c]";
            }

            return (
              <Card
                key={q.code}
                className={`overflow-hidden rounded-xl border bg-surface p-0 shadow-none transition-colors duration-150 ${borderCls}`}
              >
                <Card.Header className="flex flex-row items-start justify-between gap-2 px-4 pb-2 pt-3">
                  <div className="min-w-0">
                    <div className="flex items-center gap-2">
                      <span className="font-mono text-sm font-semibold text-foreground">
                        {q.code}
                      </span>
                      <span className="font-mono text-xs text-muted">
                        {q.index_group} · {q.exchange}
                      </span>
                    </div>
                    <p className="mt-0.5 truncate text-xs text-muted">{q.name}</p>
                  </div>

                  <div className="flex shrink-0 items-center gap-1.5">
                    {renderSignalText(q)}
                    <Tooltip delay={200}>
                      <Button
                        isIconOnly
                        size="sm"
                        variant="ghost"
                        aria-label={`放大查看 ${q.code}`}
                        className="h-7 w-7 min-w-7 rounded-md text-muted hover:text-foreground"
                        onPress={() => onOpenDetail(q.code)}
                      >
                        <Expand className="h-3.5 w-3.5 stroke-[1.5]" />
                      </Button>
                      <Tooltip.Content>放大查看多周期高清图表与缩放</Tooltip.Content>
                    </Tooltip>
                  </div>
                </Card.Header>

                <Card.Content className="space-y-1 px-4 py-0">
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
                    <div className="text-xs text-muted">
                      相对基准{" "}
                      <span
                        className={`font-mono font-medium ${ashareTextClass(q.rel_premium_pct)}`}
                      >
                        {fmtSigned(q.rel_premium_pct, 2, "%")}
                      </span>
                    </div>
                  </div>

                  {period !== "intraday" && lastK ? (
                    <div className="flex flex-wrap items-center gap-2.5 font-mono text-xs tabular-nums text-muted">
                      <span className="text-[#d97706] dark:text-[#e5a93c]">
                        MA5 {lastK.ma5?.toFixed(3) ?? "--"}
                      </span>
                      <span>MA10 {lastK.ma10?.toFixed(3) ?? "--"}</span>
                      <span>MA20 {lastK.ma20?.toFixed(3) ?? "--"}</span>
                    </div>
                  ) : (
                    <div className="flex items-center justify-between font-mono text-xs tabular-nums text-muted">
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
                    role="button"
                    tabIndex={0}
                    className="cursor-pointer outline-none"
                    onClick={() => onOpenDetail(q.code)}
                    onKeyDown={(e) => {
                      if (e.key === "Enter" || e.key === " ") {
                        e.preventDefault();
                        onOpenDetail(q.code);
                      }
                    }}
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
                </Card.Content>

                <Card.Footer className="grid grid-cols-3 gap-2 border-t border-border bg-surface-secondary/50 px-4 py-2.5 text-xs tabular-nums">
                  <div>
                    <div className="text-muted">5m 量比 / 成交</div>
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
                        {q.vol_ratio_5m.toFixed(2)}x
                      </span>{" "}
                      / {q.amount_5m_wan.toFixed(0)}万
                    </div>
                  </div>

                  <div>
                    <div className="text-muted">全天 / 主力</div>
                    <div className="mt-1 font-mono font-medium text-foreground">
                      {amtYi.toFixed(1)}亿 /{" "}
                      <span className={ashareTextClass(mainYi)}>
                        {fmtSigned(mainYi, 1)}
                      </span>
                    </div>
                  </div>

                  <div>
                    <div className="text-muted">五档买 / 卖(万)</div>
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
                </Card.Footer>
              </Card>
            );
          })}
        </div>
      ) : (
        /* TABLE VIEW */
        <Card className="overflow-hidden rounded-xl border border-border bg-surface p-0 shadow-none">
          <div className="overflow-x-auto">
            <table className="w-full border-collapse text-left text-xs tabular-nums">
              <thead>
                <tr className="border-b border-border bg-surface-secondary/60 text-muted">
                  <th className="px-4 py-2.5 font-medium">代码 / 名称</th>
                  <th className="px-3 py-2.5 font-medium">分组</th>
                  <th className="px-3 py-2.5 text-right font-medium">现价</th>
                  <th className="px-3 py-2.5 text-right font-medium">涨跌幅</th>
                  <th className="px-3 py-2.5 text-right font-medium">相对溢价</th>
                  <th className="px-3 py-2.5 text-right font-medium">5m成交(万)</th>
                  <th className="px-3 py-2.5 text-right font-medium">5m量比</th>
                  <th className="px-3 py-2.5 text-right font-medium">全天成交(亿)</th>
                  <th className="px-3 py-2.5 text-right font-medium">主力净流(亿)</th>
                  <th className="px-3 py-2.5 text-right font-medium">五档买/卖(万)</th>
                  <th className="px-4 py-2.5 font-medium">信号状态</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border">
                {filteredQuotes.length === 0 ? (
                  <tr>
                    <td colSpan={11} className="px-4 py-8 text-center text-muted">
                      暂无监控标的
                    </td>
                  </tr>
                ) : (
                  filteredQuotes.map((q) => {
                    const amtYi = (q.amount || 0) / 1e8;
                    const mainYi = (q.main_net_inflow || 0) / 1e8;
                    return (
                      <tr
                        key={q.code}
                        onClick={() => onOpenDetail(q.code)}
                        className="cursor-pointer transition-colors hover:bg-surface-secondary/60"
                      >
                        <td className="px-4 py-2.5">
                          <div className="flex items-center gap-2">
                            <span className="font-mono font-medium text-foreground">
                              {q.code}
                            </span>
                            <span className="text-muted">{q.name}</span>
                          </div>
                        </td>
                        <td className="px-3 py-2.5 font-mono text-muted">{q.index_group}</td>
                        <td className="px-3 py-2.5 text-right font-mono font-medium">
                          {q.price.toFixed(3)}
                        </td>
                        <td
                          className={`px-3 py-2.5 text-right font-mono font-medium ${ashareTextClass(q.pct_chg)}`}
                        >
                          {fmtSigned(q.pct_chg, 2, "%")}
                        </td>
                        <td
                          className={`px-3 py-2.5 text-right font-mono ${ashareTextClass(q.rel_premium_pct)}`}
                        >
                          {fmtSigned(q.rel_premium_pct, 2, "%")}
                        </td>
                        <td className="px-3 py-2.5 text-right font-mono">
                          {q.amount_5m_wan.toFixed(0)}
                        </td>
                        <td
                          className={`px-3 py-2.5 text-right font-mono font-medium ${
                            q.vol_ratio_5m >= 3
                              ? "text-[#dc2626] dark:text-[#e5484d]"
                              : q.vol_ratio_5m >= 2
                                ? "text-[#d97706] dark:text-[#e5a93c]"
                                : ""
                          }`}
                        >
                          {q.vol_ratio_5m.toFixed(2)}x
                        </td>
                        <td className="px-3 py-2.5 text-right font-mono">
                          {amtYi.toFixed(2)}
                        </td>
                        <td
                          className={`px-3 py-2.5 text-right font-mono font-medium ${ashareTextClass(mainYi)}`}
                        >
                          {fmtSigned(mainYi, 2)}
                        </td>
                        <td className="px-3 py-2.5 text-right font-mono">
                          <span className="text-[#dc2626] dark:text-[#e5484d]">
                            {q.bid5_amount_wan.toFixed(0)}
                          </span>{" "}
                          /{" "}
                          <span className="text-[#16a34a] dark:text-[#4cc38a]">
                            {q.ask5_amount_wan.toFixed(0)}
                          </span>
                        </td>
                        <td className="px-4 py-2.5">
                          {renderSignalText(q) || (
                            <span className="text-xs text-muted">平稳</span>
                          )}
                        </td>
                      </tr>
                    );
                  })
                )}
              </tbody>
            </table>
          </div>
        </Card>
      )}
    </div>
  );
}
