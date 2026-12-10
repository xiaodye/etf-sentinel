import type { GroupSummary } from "../types/api";
import { ashareTextClass, fmtSigned } from "../lib/format";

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
  if (!groups.length) return null;

  return (
    <div className="grid grid-cols-2 gap-2 sm:grid-cols-4 lg:grid-cols-7">
      {groups.map((g) => {
        const isSelected = selectedGroup === g.group;
        const hasStrong = g.active_strong > 0;
        const hasWarn = g.active_warn > 0;

        let borderCls = "border-border bg-surface hover:border-foreground/30";
        if (hasStrong) {
          borderCls =
            "border-border border-l-2 border-l-[#dc2626] dark:border-l-[#e5484d] bg-surface";
        } else if (hasWarn) {
          borderCls =
            "border-border border-l-2 border-l-[#d97706] dark:border-l-[#e5a93c] bg-surface";
        }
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
              {hasStrong ? (
                <span className="shrink-0 font-mono text-xs font-medium text-[#dc2626] dark:text-[#e5484d]">
                  共振 {g.active_strong}
                </span>
              ) : hasWarn ? (
                <span className="shrink-0 font-mono text-xs font-medium text-[#d97706] dark:text-[#e5a93c]">
                  异动 {g.active_warn}
                </span>
              ) : null}
            </div>

            <div className="flex items-baseline justify-between text-xs tabular-nums">
              <span className="text-muted">基准</span>
              <span className={`font-mono font-medium ${ashareTextClass(g.benchmark_pct)}`}>
                {fmtSigned(g.benchmark_pct, 2, "%")}
              </span>
            </div>

            <div className="flex items-baseline justify-between text-xs tabular-nums">
              <span className="font-mono text-muted">
                {g.total_amount_yi.toFixed(2)}亿
              </span>
              <span className={`font-mono font-medium ${ashareTextClass(g.total_main_yi)}`}>
                {fmtSigned(g.total_main_yi, 2, "亿")}
              </span>
            </div>
          </button>
        );
      })}
    </div>
  );
}
