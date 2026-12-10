import { useEffect, useState } from "react";
import { useMutation } from "@tanstack/react-query";
import { Button, Card, Input, Label, Separator, Switch, toast } from "@heroui/react";
import { Save, Sliders } from "lucide-react";
import { sentinelApi } from "../../lib/api";
import type {
  BooleanThresholdKey,
  NumericThresholdKey,
  ThresholdsConfig,
} from "../../types/api";

const NUMBER_FIELDS: Array<{ key: NumericThresholdKey; label: string; step?: string }> = [
  { key: "warn_vol_ratio_5m", label: "5m 单只异动量比 (x)", step: "0.1" },
  { key: "strong_vol_ratio_5m", label: "5m 强爆量量比 (x)", step: "0.1" },
  { key: "warn_vol_ratio_1m", label: "1m 瞬时异动量比 (x)", step: "0.1" },
  { key: "strong_vol_ratio_1m", label: "1m 瞬时强爆量 (x)", step: "0.1" },
  { key: "min_amount_5m_wan", label: "5m 最低成交门槛 (万)", step: "500" },
  { key: "strong_amount_5m_wan", label: "5m 强爆量门槛 (万)", step: "1000" },
  { key: "min_amount_1m_wan", label: "1m 最低成交门槛 (万)", step: "200" },
  { key: "premium_threshold_pct", label: "相对指数溢价门槛 (%)", step: "0.02" },
  { key: "big_flow_5m_wan", label: "5m 主力净流门槛 (万)", step: "500" },
  { key: "resonance_window_sec", label: "共振时间窗口 (秒)", step: "10" },
  { key: "same_group_resonance_count", label: "同指数共振只数", step: "1" },
  { key: "cross_group_resonance_count", label: "跨指数共振只数", step: "1" },
  { key: "warn_cooldown_min", label: "普通告警冷却 (分钟)", step: "1" },
  { key: "strong_cooldown_min", label: "强共振冷却 (分钟)", step: "1" },
  { key: "open_guard_minutes", label: "开盘降敏时长 (分钟)", step: "1" },
  { key: "open_guard_multiplier", label: "开盘降敏倍数", step: "0.1" },
  { key: "baseline_days", label: "基线回看交易天数", step: "1" },
];

const SWITCH_FIELDS: Array<{ key: BooleanThresholdKey; label: string }> = [
  { key: "enable_warn_push", label: "推送单只异动卡片" },
  { key: "enable_strong_push", label: "推送强共振卡片" },
  { key: "enable_close_report", label: "15:10 收盘量价快报" },
  { key: "enable_preopen_share_report", label: "08:45 官方份额实锤" },
];

interface ThresholdsSettingsCardProps {
  initialThresholds: ThresholdsConfig;
  onSaved: () => void;
}

export function ThresholdsSettingsCard({
  initialThresholds,
  onSaved,
}: ThresholdsSettingsCardProps) {
  const [thresholds, setThresholds] = useState<ThresholdsConfig>(initialThresholds);

  useEffect(() => {
    setThresholds(initialThresholds);
  }, [initialThresholds]);

  const saveMutation = useMutation({
    mutationFn: () => sentinelApi.saveThresholds(thresholds),
    onSuccess: () => {
      toast.success("监控阈值已保存", {
        description: "新阈值与推送开关已即时持久生效",
      });
      onSaved();
    },
    onError: (err) => {
      toast.danger("保存阈值失败", {
        description: err instanceof Error ? err.message : String(err),
      });
    },
  });

  return (
    <Card className="overflow-hidden rounded-xl border border-border bg-surface p-0 shadow-none">
      <Card.Header className="flex flex-row flex-wrap items-center justify-between gap-2 border-b border-border px-4 py-3">
        <div className="flex items-center gap-2">
          <Sliders className="h-4 w-4 stroke-[1.75] text-foreground" />
          <span className="text-sm font-semibold text-foreground">
            盘中异动与共振检测阈值（热生效）
          </span>
        </div>
        <Button
          size="sm"
          variant="primary"
          className="h-8 rounded-lg px-3.5 text-xs font-medium"
          isDisabled={saveMutation.isPending}
          onPress={() => saveMutation.mutate()}
        >
          <Save className="h-3.5 w-3.5 stroke-[1.5]" />
          <span>{saveMutation.isPending ? "保存中..." : "保存阈值"}</span>
        </Button>
      </Card.Header>

      <Card.Content className="space-y-4 p-4">
        <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-4">
          {NUMBER_FIELDS.map((f) => (
            <div key={f.key} className="space-y-1">
              <Label htmlFor={`th-${f.key}`} className="text-[11px] text-muted">
                {f.label}
              </Label>
              <Input
                id={`th-${f.key}`}
                type="number"
                step={f.step || "0.1"}
                variant="secondary"
                fullWidth
                className="h-8 font-mono text-xs tabular-nums"
                value={String(thresholds[f.key] ?? "")}
                onChange={(e) => {
                  const num = Number(e.target.value);
                  setThresholds((prev) => ({
                    ...prev,
                    [f.key]: Number.isFinite(num) ? num : 0,
                  }));
                }}
              />
            </div>
          ))}
        </div>

        <Separator />

        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          {SWITCH_FIELDS.map((sf) => (
            <Switch
              key={sf.key}
              size="sm"
              className="flex flex-row items-center gap-2.5"
              isSelected={Boolean(thresholds[sf.key])}
              onChange={(checked) =>
                setThresholds((prev) => ({ ...prev, [sf.key]: checked }))
              }
            >
              <Switch.Control>
                <Switch.Thumb />
              </Switch.Control>
              <Switch.Content>
                <Label className="text-xs font-normal text-foreground">{sf.label}</Label>
              </Switch.Content>
            </Switch>
          ))}
        </div>
      </Card.Content>
    </Card>
  );
}
