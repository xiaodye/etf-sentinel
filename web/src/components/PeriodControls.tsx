import { Button, ButtonGroup } from "@heroui/react";
import type { ChartPeriod, DailySubPane } from "../types/api";

export const PERIOD_OPTIONS: Array<{ key: ChartPeriod; label: string }> = [
  { key: "intraday", label: "分时" },
  { key: "5m", label: "5分" },
  { key: "15m", label: "15分" },
  { key: "60m", label: "60分" },
  { key: "1d", label: "日K" },
  { key: "1w", label: "周K" },
];

interface PeriodControlsProps {
  period: ChartPeriod;
  onChangePeriod: (period: ChartPeriod) => void;
  dailySubPane: DailySubPane;
  onChangeDailySubPane: (subPane: DailySubPane) => void;
  compact?: boolean;
}

export function PeriodControls({
  period,
  onChangePeriod,
  dailySubPane,
  onChangeDailySubPane,
  compact = false,
}: PeriodControlsProps) {
  const periodBtnCls = compact
    ? "h-8 min-w-11 px-2.5 text-xs font-medium"
    : "h-8 min-w-12 px-3 text-xs font-medium";
  const subBtnCls = compact
    ? "h-8 px-2.5 text-xs font-medium"
    : "h-8 px-3 text-xs font-medium";

  return (
    <>
      <ButtonGroup size="sm" variant="outline">
        {PERIOD_OPTIONS.map((opt) => (
          <Button
            key={opt.key}
            size="sm"
            variant={period === opt.key ? "primary" : "outline"}
            className={periodBtnCls}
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
            className={subBtnCls}
            onPress={() => onChangeDailySubPane("volume")}
          >
            成交额
          </Button>
          <Button
            size="sm"
            variant={dailySubPane === "net_flow" ? "primary" : "outline"}
            className={subBtnCls}
            onPress={() => onChangeDailySubPane("net_flow")}
          >
            官方净申赎(亿)
          </Button>
        </ButtonGroup>
      )}
    </>
  );
}
