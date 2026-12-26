import { useMemo } from "react";
import type { GroupSummary } from "../types/api";
import {
  STALE_FLOW_BADGE_CLASS,
  ashareTextClass,
  describeMainFlowYi,
  fmtSigned,
  getSignalVisualStyle,
} from "../lib/format";
import {
  OTHER_GROUP_KEY,
  aggregateDisplayGroups,
  isOtherSubGroup,
} from "../lib/groups";

interface ResonanceStripProps {
  groups: GroupSummary[];
  selectedGroup: string;
  onSelectGroup: (grp: string) => void;
}

export function ResonanceStrip({
  groups,
  selectedGroup,
  onSelectGroup,
}: ResonanceStripProps) {
  const displayGroups = useMemo(() => aggregateDisplayGroups(groups), [groups]);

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
                  {hasStrong ? `共振 ${g.active_strong}` : `异动 ${g.active_warn}`}
                </span>
              ) : null}
            </div>

            <div className="flex items-baseline justify-between text-xs tabular-nums">
              <span className="text-muted">{isOther ? "均涨跌" : "基准"}</span>
              <span className={`font-mono font-medium ${ashareTextClass(g.benchmark_pct)}`}>
                {fmtSigned(g.benchmark_pct, 2, "%")}
              </span>
            </div>

            {(() => {
              const mf = describeMainFlowYi(
                g.total_main_yi,
                g.main_flow_status,
                2,
                "亿",
                g.main_flow_updated_at
              );
              return (
                <div
                  className="flex items-baseline justify-between gap-1 text-xs tabular-nums"
                  title={mf.title || undefined}
                >
                  <span className="font-mono text-muted">
                    {g.total_amount_yi.toFixed(2)}亿
                  </span>
                  <span className={`inline-flex items-baseline gap-1 font-mono font-medium ${mf.colorCls}`}>
                    <span>{mf.text}</span>
                    {mf.staleLabel && (
                      <span className={STALE_FLOW_BADGE_CLASS}>{mf.staleLabel}</span>
                    )}
                  </span>
                </div>
              );
            })()}
          </button>
        );
      })}
    </div>
  );
}
