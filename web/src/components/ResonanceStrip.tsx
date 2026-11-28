import React from "react";
import { Card, CardBody, Chip } from "@heroui/react";
import { Flame, Layers } from "lucide-react";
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
    <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-7">
      {groups.map((g) => {
        const isSelected = selectedGroup === g.group;
        const hasStrong = g.active_strong > 0;
        const hasWarn = g.active_warn > 0;

        let ringCls = "border-default-200/80 hover:border-default-400";
        if (hasStrong) {
          ringCls = "border-rose-500 shadow-lg shadow-rose-500/15";
        } else if (hasWarn) {
          ringCls = "border-amber-500/80 shadow-md shadow-amber-500/10";
        }
        if (isSelected) {
          ringCls += " ring-2 ring-primary";
        }

        return (
          <Card
            key={g.group}
            isPressable
            onPress={() => onSelectGroup(isSelected ? "ALL" : g.group)}
            className={`border bg-content1/90 transition-all ${ringCls}`}
            shadow="sm"
          >
            <CardBody className="gap-1.5 p-3">
              <div className="flex items-center justify-between gap-1">
                <div className="flex items-center gap-1.5 truncate">
                  <Layers className="h-3.5 w-3.5 shrink-0 text-default-400" />
                  <span className="truncate text-xs font-bold">{g.benchmark_name}</span>
                  <span className="text-[11px] text-default-400">({g.etf_count})</span>
                </div>
                {hasStrong ? (
                  <Chip
                    size="sm"
                    color="danger"
                    variant="solid"
                    startContent={<Flame className="ml-0.5 h-3 w-3" />}
                    className="h-4 px-1 text-[10px]"
                  >
                    共振{g.active_strong}
                  </Chip>
                ) : hasWarn ? (
                  <Chip size="sm" color="warning" variant="flat" className="h-4 px-1 text-[10px]">
                    异动{g.active_warn}
                  </Chip>
                ) : (
                  <span className="h-2 w-2 rounded-full bg-emerald-500/70" title="平稳" />
                )}
              </div>

              <div className="flex items-baseline justify-between tabular-nums text-xs">
                <span className="text-default-500">基准</span>
                <span className={`font-bold ${ashareTextClass(g.benchmark_pct)}`}>
                  {fmtSigned(g.benchmark_pct, 2, "%")}
                </span>
              </div>

              <div className="flex items-baseline justify-between tabular-nums text-[11px]">
                <span className="text-default-400">成交 {g.total_amount_yi.toFixed(1)}亿</span>
                <span className={`font-semibold ${ashareTextClass(g.total_main_yi)}`}>
                  主力 {fmtSigned(g.total_main_yi, 1, "亿")}
                </span>
              </div>
            </CardBody>
          </Card>
        );
      })}
    </div>
  );
};
