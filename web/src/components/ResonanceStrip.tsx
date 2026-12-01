import React from "react";
import { Card, CardBody } from "@heroui/react";
import type { GroupSummary } from "../types/api";
import { ashareTextClass, fmtSigned } from "../lib/format";

interface ResonanceStripProps {
  groups: GroupSummary[];
  selectedGroup: string;
  onSelectGroup: (grp: string) => void;
}

export const ResonanceStrip: React.FC<ResonanceStripProps> = ({
  groups,
  selectedGroup,
  onSelectGroup,
}) => {
  return (
    <div className="grid grid-cols-2 gap-2 sm:grid-cols-4 lg:grid-cols-7">
      {groups.map((g) => {
        const isSelected = selectedGroup === g.group;
        const hasStrong = g.active_strong > 0;
        const hasWarn = g.active_warn > 0;

        let borderCls = "border-divider bg-content1 hover:border-foreground/25";
        if (hasStrong) {
          borderCls = "border-divider border-l-2 border-l-[#dc2626] dark:border-l-[#e5484d] bg-content1";
        } else if (hasWarn) {
          borderCls = "border-divider border-l-2 border-l-[#d97706] dark:border-l-[#e5a93c] bg-content1";
        }
        if (isSelected) {
          borderCls += " bg-content2 border-foreground/30";
        }

        return (
          <Card
            key={g.group}
            isPressable
            shadow="none"
            onPress={() => onSelectGroup(isSelected ? "ALL" : g.group)}
            className={`rounded-xl border transition-colors duration-150 ${borderCls}`}
          >
            <CardBody className="gap-2 p-3">
              <div className="flex items-center justify-between gap-2">
                <div className="flex items-center gap-1 truncate">
                  <span className="truncate text-xs font-medium text-foreground">
                    {g.benchmark_name}
                  </span>
                  <span className="font-mono text-xs text-default-400">({g.etf_count})</span>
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

              <div className="flex items-baseline justify-between tabular-nums text-xs">
                <span className="text-default-400">基准</span>
                <span className={`font-mono font-medium ${ashareTextClass(g.benchmark_pct)}`}>
                  {fmtSigned(g.benchmark_pct, 2, "%")}
                </span>
              </div>

              <div className="flex items-baseline justify-between tabular-nums text-xs">
                <span className="font-mono text-default-400">
                  {g.total_amount_yi.toFixed(2)}亿
                </span>
                <span className={`font-mono font-medium ${ashareTextClass(g.total_main_yi)}`}>
                  {fmtSigned(g.total_main_yi, 2, "亿")}
                </span>
              </div>
            </CardBody>
          </Card>
        );
      })}
    </div>
  );
};
