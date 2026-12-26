import { useMemo, useState } from "react";
import { Button, ButtonGroup, Card, Chip } from "@heroui/react";
import {
  ArrowDown,
  ArrowUp,
  ArrowUpDown,
  ChevronDown,
  ChevronRight,
  ChevronsDownUp,
  ChevronsUpDown,
  Layers,
  ListOrdered,
} from "lucide-react";
import { ashareTextClass, fmtSigned } from "../lib/format";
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
import { useCollapsibleGroups } from "../lib/useCollapsibleGroups";
import type { MissingShareWatchlistItem, ShareBreakdownRow } from "../types/api";

interface ShareBreakdownTableProps {
  latestDate: string | null | undefined;
  szseLatestDate: string | null | undefined;
  breakdown: readonly ShareBreakdownRow[];
  missingLatest: readonly MissingShareWatchlistItem[];
}

export function ShareBreakdownTable({
  latestDate,
  szseLatestDate,
  breakdown,
  missingLatest,
}: ShareBreakdownTableProps) {
  const [viewMode, setViewMode] = useState<"grouped" | "flat">("grouped");
  const [sortState, setSortState] = useState<ShareSortState>(DEFAULT_SHARE_SORT);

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

  const groupKeys = useMemo(
    () => groupedBuckets.map((bucket) => bucket.meta.key),
    [groupedBuckets]
  );
  const { collapsedGroups, allCollapsed, toggleGroup, toggleAllGroups } =
    useCollapsibleGroups(groupKeys);

  const formatMissingLabel = (exchange: string, withDate = false) => {
    if (exchange !== "SZ") return "当日未披露";
    if (szseLatestDate && latestDate && szseLatestDate > latestDate) {
      return withDate ? `深市该日缺失(最新${szseLatestDate})` : "深市该日缺失";
    }
    return withDate ? `深市未更新(${szseLatestDate || "暂无"})` : "深市未更新";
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
          onClick={() => setSortState((prev) => nextShareSortState(prev, field))}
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
    <Card className="overflow-hidden rounded-xl border border-border bg-surface p-0 shadow-none">
      <Card.Header className="flex flex-row flex-wrap items-center justify-between gap-2 border-b border-border px-4 py-3">
        <div>
          <span className="text-sm font-semibold text-foreground">
            最新披露日 ({latestDate || "--"}) 各宽基官方份额增减明细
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
              groupedBuckets.flatMap((bucket) => {
                const isCollapsed = collapsedGroups.has(bucket.meta.key);
                const totalCount = bucket.presentCount + bucket.missingCount;
                const headerRow = (
                  <tr
                    key={`group-${bucket.meta.key}`}
                    onClick={() => toggleGroup(bucket.meta.key)}
                    className="cursor-pointer bg-surface-secondary/50 transition-colors hover:bg-surface-secondary/80"
                  >
                    <td colSpan={3} className="px-4 py-2">
                      <button
                        type="button"
                        aria-expanded={!isCollapsed}
                        onClick={(e) => {
                          e.stopPropagation();
                          toggleGroup(bucket.meta.key);
                        }}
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
                );

                return isCollapsed
                  ? [headerRow]
                  : [headerRow, ...bucket.rows.map((entry) => renderShareRow(entry))];
              })
            )}
          </tbody>
        </table>
      </div>
    </Card>
  );
}
