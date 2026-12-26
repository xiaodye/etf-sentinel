import { useMemo } from "react";
import type { GroupSummary, RealtimeQuote } from "../types/api";
import {
  ashareTextClass,
  fmtSigned,
  formatActionPattern,
  getSignalVisualStyle,
} from "../lib/format";
import {
  OTHER_GROUP_KEY,
  aggregateDisplayGroups,
  isOtherSubGroup,
} from "../lib/groups";

interface ResonanceStripProps {
  groups: GroupSummary[];
  quotes?: RealtimeQuote[];
  selectedGroup: string;
  onSelectGroup: (grp: string) => void;
}

export function ResonanceStrip({
  groups,
  quotes = [],
  selectedGroup,
  onSelectGroup,
}: ResonanceStripProps) {
  const displayGroups = useMemo(
    () => aggregateDisplayGroups(groups, quotes),
    [groups, quotes]
  );

  if (!displayGroups.length) return null;

  return (
    <div className="grid grid-cols-2 gap-2 sm:grid-cols-4 lg:grid-cols-7">
      {displayGroups.map((g) => {
        const isOther = g.group === OTHER_GROUP_KEY;
        const isSelected =
          selectedGroup === g.group || (isOther && isOtherSubGroup(selectedGroup));
        const hasStrong = g.active_strong > 0;
        const hasWarn = g.active_warn > 0;

        const activeLevel = hasStrong ? "STRONG" : hasWarn ? "WARN" : "NORMAL";
        const signalStyle = getSignalVisualStyle(activeLevel, g.direction_bias);

        let borderCls =
          activeLevel === "NORMAL"
            ? "border-border bg-surface hover:border-foreground/30"
            : `border-border border-l-2 ${signalStyle.leftAccentCls} bg-surface`;
        if (isSelected) {
          borderCls += " bg-surface-secondary border-foreground/40 ring-1 ring-foreground/15";
        }

        return (
          <button
            key={g.group}
            type="button"
            aria-pressed={isSelected}
            onClick={() => onSelectGroup(isSelected ? "ALL" : g.group)}
            className={`flex flex-col gap-2 rounded-xl border p-3 text-left transition-colors duration-150 cursor-pointer ${borderCls}`}
          >
            <div className="flex items-center justify-between gap-2">
              <div className="flex min-w-0 items-center gap-1">
                <span className="truncate text-xs font-medium text-foreground">
                  {g.benchmark_name}
                </span>
                <span className="font-mono text-xs text-muted">({g.etf_count})</span>
              </div>
              {activeLevel !== "NORMAL" ? (
                <span className={`shrink-0 font-mono text-xs font-medium ${signalStyle.textCls}`}>
                  {g.dominant_pattern
                    ? formatActionPattern(g.dominant_pattern)
                    : hasStrong
                      ? `共振 ${g.active_strong}`
                      : `异动 ${g.active_warn}`}
                </span>
              ) : g.secondary_share_surge != null && g.secondary_share_surge >= 1.6 ? (
                <span className="shrink-0 rounded bg-[#d97706]/12 px-1.5 py-0.5 font-mono text-[10px] font-medium text-[#b45309] dark:text-[#e5a93c]">
                  次龙头 {g.secondary_share_surge.toFixed(1)}x
                </span>
              ) : g.futures_causality === "ETF_LED" ? (
                <span className="shrink-0 rounded bg-[#dc2626]/10 px-1.5 py-0.5 text-[10px] font-medium text-[#dc2626] dark:bg-[#e5484d]/15 dark:text-[#e5484d]">
                  现货主导
                </span>
              ) : g.futures_causality === "FUTURES_LED" ? (
                <span className="shrink-0 rounded bg-sky-500/10 px-1.5 py-0.5 text-[10px] font-medium text-sky-600 dark:text-sky-400">
                  期指主导
                </span>
              ) : null}
            </div>

            <div className="flex items-baseline justify-between text-xs tabular-nums">
              <span className="text-muted">{isOther ? "均涨跌" : "基准"}</span>
              <span className={`font-mono font-medium ${ashareTextClass(g.benchmark_pct)}`}>
                {fmtSigned(g.benchmark_pct, 2, "%")}
              </span>
            </div>

            <div
              className="flex items-baseline justify-between gap-1 text-xs tabular-nums"
              title={
                g.avg_iopv_premium_source === "iopv"
                  ? "全天成交额 / 组内平均真 IOPV 折溢价"
                  : "全天成交额 / 组内平均代理折溢价（相对基准指数）"
              }
            >
              <span className="font-mono text-muted">
                {g.total_amount_yi.toFixed(2)}亿
              </span>
              <span className="inline-flex items-baseline gap-1 font-mono font-medium">
                <span className="font-sans text-[11px] font-normal text-muted">
                  {g.avg_iopv_premium_source === "iopv" ? "IOPV" : "代理"}
                </span>
                <span
                  className={ashareTextClass(
                    g.avg_iopv_premium_pct ?? g.avg_rel_premium_pct
                  )}
                >
                  {fmtSigned(g.avg_iopv_premium_pct ?? g.avg_rel_premium_pct, 2, "%")}
                </span>
              </span>
            </div>

            {typeof g.est_intraday_net_flow_yi === "number" && (
              <div
                className="flex items-baseline justify-between gap-1 text-[11px] tabular-nums text-muted"
                title="盘中主动流 + IOPV 修正估算净流（估算口径）"
              >
                <span>估算净流(估)</span>
                <span
                  className={`font-mono font-medium ${ashareTextClass(g.est_intraday_net_flow_yi)}`}
                >
                  {fmtSigned(g.est_intraday_net_flow_yi, 2, "亿")}
                </span>
              </div>
            )}
          </button>
        );
      })}
    </div>
  );
}
