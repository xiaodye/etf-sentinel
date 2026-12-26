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
import {
  ashareTextClass,
  describeVolRatio5m,
  fmtSigned,
  formatActionPattern,
  formatAlertBadge,
  getEffectivePremium,
  getSignalVisualStyle,
} from "../lib/format";
import { IntradayMiniChart } from "./IntradayMiniChart";
import { PeriodControls } from "./PeriodControls";
import {
  OTHER_GROUP_KEY,
  OTHER_GROUP_LABEL,
  isOtherSubGroup,
} from "../lib/groups";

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
  { id: "rel_premium_pct", label: "按真IOPV折溢价" },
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
        : selectedGroup === OTHER_GROUP_KEY
          ? quotes.filter((q) => isOtherSubGroup(q.index_group))
          : quotes.filter((q) => q.index_group === selectedGroup);

    if (sortBy === "default") return base;
    if (sortBy === "rel_premium_pct") {
      return [...base].sort(
        (a, b) => getEffectivePremium(b).value - getEffectivePremium(a).value
      );
    }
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
    const score = Number(q.confidence_score || 0);
    const patLabel = formatActionPattern(q.action_pattern);
    const label =
      patLabel && score > 0
        ? `${patLabel} · ${score}分`
        : patLabel || formatAlertBadge(q.signal_level, q.signal_direction);
    const { textCls } = getSignalVisualStyle(q.signal_level, q.signal_direction);
    return <span className={`font-mono text-xs font-medium ${textCls}`}>{label}</span>;
  };

  return (
    <div className="space-y-4">
      {/* Toolbar */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-2.5">
          <PeriodControls
            period={period}
            onChangePeriod={onChangePeriod}
            dailySubPane={dailySubPane}
            onChangeDailySubPane={onChangeDailySubPane}
          />

          {klineLoading && <Spinner size="sm" />}

          {selectedGroup !== "ALL" && (
            <Button
              size="sm"
              variant="outline"
              className="h-8 rounded-lg px-3 text-xs text-muted"
              onPress={() => onSelectGroup("ALL")}
            >
              清除分组 ({selectedGroup === OTHER_GROUP_KEY ? OTHER_GROUP_LABEL : selectedGroup})
            </Button>
          )}

          <span className="hidden 2xl:inline text-xs text-muted">
            {period === "intraday"
              ? `${sampleDate ? `${sampleDate} · ` : ""}上窗格 价格/VWAP/昨收 · 下窗格 成交额/≥3x金色爆量/15日中位基线`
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
            const vr = describeVolRatio5m(q);
            const prem = getEffectivePremium(q);
            const kBars = klineMap[q.code]?.bars;
            const lastK = kBars?.length ? kBars[kBars.length - 1] : null;
            const displayVwap =
              q.vwap && q.vwap > 0
                ? q.vwap
                : intradayMap[q.code]?.bars?.slice(-1)[0]?.vwap || q.price;

            const borderCls =
              q.signal_level === "NORMAL"
                ? "border-border hover:border-foreground/30"
                : `border-border border-l-2 ${getSignalVisualStyle(q.signal_level, q.signal_direction).leftAccentCls}`;

            return (
              <Card
                key={q.code}
                className={`overflow-hidden rounded-xl border bg-surface p-0 shadow-none transition-colors duration-150 ${borderCls}`}
              >
                <Card.Header className="flex flex-row items-start justify-between gap-2 px-4 pb-2 pt-3">
                  <div className="min-w-0">
                    <div className="flex items-center gap-1.5">
                      <span className="font-mono text-sm font-semibold text-foreground">
                        {q.code}
                      </span>
                      <span className="font-mono text-xs text-muted">
                        {q.index_group} · {q.exchange}
                      </span>
                      {q.role === "secondary" && (
                        <span className="rounded bg-surface-secondary px-1.5 py-0.5 text-[10px] font-medium text-muted">
                          汇金次龙头
                        </span>
                      )}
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
                    <div
                      className="flex items-center gap-1 text-xs text-muted"
                      title={
                        prem.isIopv
                          ? `交易所实时 IOPV ${q.iopv?.toFixed(4) ?? "--"} · 60s跃迁 ${fmtSigned(q.delta_prem_60s, 2, "%")}`
                          : `代理口径（相对基准指数溢价） · 60s跃迁 ${fmtSigned(q.delta_prem_60s, 2, "%")}`
                      }
                    >
                      <span className="rounded border border-border px-1 py-0 text-[10px] font-mono">
                        {prem.sourceLabel}
                      </span>
                      <span
                        className={`font-mono font-medium ${ashareTextClass(prem.value)}`}
                      >
                        {fmtSigned(prem.value, 2, "%")}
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
                        VWAP{" "}
                        <span className="text-[#d97706] dark:text-[#e5a93c]">
                          {displayVwap.toFixed(3)}
                        </span>
                      </span>
                      <span>
                        {q.iopv && q.iopv > 0
                          ? `IOPV ${q.iopv.toFixed(4)}`
                          : `昨收 ${q.pre_close.toFixed(3)}`}
                      </span>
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
                  <div title={vr.title || undefined}>
                    <div className="text-muted">5m 量比 / 成交</div>
                    <div className="mt-1 font-mono font-medium text-foreground">
                      <span className={vr.colorCls}>{vr.text}</span> /{" "}
                      {q.amount_5m_wan.toFixed(0)}万
                    </div>
                  </div>

                  <div title="盘中主动流 + IOPV 修正估算净流（估算口径）">
                    <div className="text-muted">成交额 / 估流(估)</div>
                    <div className="mt-1 font-mono font-medium text-foreground">
                      {amtYi.toFixed(2)}亿{" "}
                      <span className={ashareTextClass(q.est_intraday_net_flow_yi)}>
                        {fmtSigned(q.est_intraday_net_flow_yi ?? 0, 2)}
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
                  <th className="px-3 py-2.5 text-right font-medium">折溢价(IOPV)</th>
                  <th className="px-3 py-2.5 text-right font-medium">5m成交(万)</th>
                  <th className="px-3 py-2.5 text-right font-medium">5m量比</th>
                  <th className="px-3 py-2.5 text-right font-medium">全天成交(亿)</th>
                  <th className="px-3 py-2.5 text-right font-medium">估算净流(亿)</th>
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
                    const vr = describeVolRatio5m(q);
                    const prem = getEffectivePremium(q);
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
                            {q.role === "secondary" && (
                              <span className="rounded bg-surface-secondary px-1 py-0.5 text-[10px] text-muted">
                                次龙头
                              </span>
                            )}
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
                          className={`px-3 py-2.5 text-right font-mono ${ashareTextClass(prem.value)}`}
                          title={prem.isIopv ? `IOPV ${q.iopv?.toFixed(4) ?? "--"}` : "代理口径"}
                        >
                          <span>{fmtSigned(prem.value, 2, "%")}</span>
                          <span className="ml-1 text-[10px] text-muted">{prem.sourceLabel}</span>
                        </td>
                        <td className="px-3 py-2.5 text-right font-mono">
                          {q.amount_5m_wan.toFixed(0)}
                        </td>
                        <td
                          className={`px-3 py-2.5 text-right font-mono font-medium ${vr.colorCls}`}
                          title={vr.title || undefined}
                        >
                          {vr.text}
                        </td>
                        <td className="px-3 py-2.5 text-right font-mono">
                          {amtYi.toFixed(2)}
                        </td>
                        <td
                          className={`px-3 py-2.5 text-right font-mono font-medium ${ashareTextClass(q.est_intraday_net_flow_yi)}`}
                        >
                          {fmtSigned(q.est_intraday_net_flow_yi ?? 0, 2)}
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
