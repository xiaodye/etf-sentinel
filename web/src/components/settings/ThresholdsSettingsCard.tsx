import { type ReactNode, useEffect, useState } from "react";
import { useMutation } from "@tanstack/react-query";
import { Button, Card, Input, Label, Separator, Switch, toast } from "@heroui/react";
import { BarChart3, BellRing, Save, Shield, Sliders, Zap } from "lucide-react";
import { sentinelApi } from "../../lib/api";
import type {
  BooleanThresholdKey,
  NumericThresholdKey,
  ThresholdsConfig,
} from "../../types/api";

interface NumericFieldSpec {
  key: NumericThresholdKey;
  label: string;
  step?: string;
}

interface SwitchFieldSpec {
  key: BooleanThresholdKey;
  label: string;
}

interface ThresholdSectionSpec {
  id: string;
  title: string;
  hint: string;
  icon: ReactNode;
  fields: NumericFieldSpec[];
  switches?: SwitchFieldSpec[];
}

const THRESHOLD_SECTIONS: ThresholdSectionSpec[] = [
  {
    id: "volume",
    title: "轨道 1 · 国家队指纹评分与准入闸门",
    hint: "基于 15 日中位数基线、主/次龙头分级成交门槛与五维 0–100 置信度评分识别高纯度国家队资金流",
    icon: <BarChart3 className="h-3.5 w-3.5 stroke-[1.75] text-foreground" />,
    fields: [
      { key: "nt_warn_score", label: "国家队线索评分线 (0-100)", step: "1" },
      { key: "nt_strong_score", label: "国家队强指纹评分线 (0-100)", step: "1" },
      { key: "warn_vol_ratio_5m", label: "5m 放量闸门量比 (x)", step: "0.1" },
      { key: "warn_vol_ratio_1m", label: "1m 放量闸门量比 (x)", step: "0.1" },
      { key: "min_amount_5m_wan", label: "主龙头 5m 门槛 (万)", step: "500" },
      { key: "strong_amount_5m_wan", label: "主龙头 5m 强门槛 (万)", step: "1000" },
      { key: "min_amount_1m_wan", label: "主龙头 1m 门槛 (万)", step: "200" },
      { key: "secondary_min_amount_5m_wan", label: "次龙头 5m 门槛 (万)", step: "100" },
      { key: "secondary_strong_amount_5m_wan", label: "次龙头 5m 强门槛 (万)", step: "500" },
      { key: "secondary_min_amount_1m_wan", label: "次龙头 1m 门槛 (万)", step: "100" },
      { key: "premium_threshold_pct", label: "真 IOPV 折溢价门槛 (%)", step: "0.02" },
      { key: "resonance_window_sec", label: "国家队共振窗口 (秒)", step: "10" },
      { key: "same_group_resonance_count", label: "同指数共振只数", step: "1" },
      { key: "cross_group_resonance_count", label: "跨指数共振只数", step: "1" },
      { key: "baseline_days", label: "中位数基线天数 (5-30)", step: "1" },
    ],
    switches: [
      { key: "enable_nt_strong_push", label: "推送国家队强指纹 / 共振（默认开启）" },
      { key: "enable_nt_warn_push", label: "推送单只国家队线索（默认静默）" },
    ],
  },
  {
    id: "fast",
    title: "轨道 2 · 极速行情雷达（30s / 60s）",
    hint: "大盘/高弹性分层斜率阈值 + 流动性自适应成交保底 + 自动归因播报，与轨道 1 冷却完全隔离",
    icon: <Zap className="h-3.5 w-3.5 stroke-[1.75] text-[#dc2626] dark:text-[#e5484d]" />,
    fields: [
      { key: "fast_pct_30s_large", label: "大盘 30s 涨跌阈值 (%)", step: "0.05" },
      { key: "fast_pct_60s_large", label: "大盘 60s 涨跌阈值 (%)", step: "0.05" },
      { key: "fast_pct_30s_high_beta", label: "高弹性 30s 阈值 (%)", step: "0.05" },
      { key: "fast_pct_60s_high_beta", label: "高弹性 60s 阈值 (%)", step: "0.05" },
      { key: "fast_vol_ratio", label: "极速短时量比门槛 (x)", step: "0.1" },
      { key: "fast_min_amount_30s_wan", label: "30s 保底成交额 (万)", step: "50" },
      { key: "fast_min_amount_1m_wan", label: "1m 保底成交额 (万)", step: "100" },
      { key: "fast_resonance_window_sec", label: "极速共振聚合窗 (秒)", step: "5" },
    ],
    switches: [
      { key: "enable_radar_resonance_push", label: "推送多只同步极速雷达（默认开启）" },
      { key: "enable_radar_single_push", label: "推送单只极速急拉/跳水（默认静默）" },
    ],
  },
  {
    id: "guard",
    title: "方向隔离冷却与开盘降敏",
    hint: "买卖方向独立冷却支持 V 型反转即时穿透；开盘前几分钟自动提高门槛滤除竞价毛刺",
    icon: <Shield className="h-3.5 w-3.5 stroke-[1.75] text-[#d97706] dark:text-[#e5a93c]" />,
    fields: [
      { key: "fast_cooldown_min", label: "极速同向冷却 (分钟)", step: "1" },
      { key: "warn_cooldown_min", label: "放量单只冷却 (分钟)", step: "1" },
      { key: "strong_cooldown_min", label: "强共振冷却 (分钟)", step: "1" },
      { key: "fast_open_guard_minutes", label: "快信号开盘降敏 (分)", step: "1" },
      { key: "fast_open_guard_multiplier", label: "快信号降敏倍数", step: "0.1" },
      { key: "open_guard_minutes", label: "放量开盘降敏 (分)", step: "1" },
      { key: "open_guard_multiplier", label: "放量降敏倍数", step: "0.1" },
    ],
  },
];

const REPORT_SWITCH_FIELDS: SwitchFieldSpec[] = [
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
            盘中双轨检测与共振阈值（热生效）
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
        {THRESHOLD_SECTIONS.map((sec, idx) => (
          <div key={sec.id} className="space-y-2.5">
            {idx > 0 && <Separator />}
            <div className="space-y-0.5">
              <div className="flex items-center gap-1.5 text-xs font-semibold text-foreground">
                {sec.icon}
                <span>{sec.title}</span>
              </div>
              <p className="text-[11px] text-muted">{sec.hint}</p>
            </div>

            <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-3 lg:grid-cols-4">
              {sec.fields.map((f) => (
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
            {sec.switches && sec.switches.length > 0 && (
              <div className="grid grid-cols-1 gap-2 rounded-lg border border-border/70 bg-surface-secondary/40 px-3 py-2.5 sm:grid-cols-2">
                {sec.switches.map((sf) => (
                  <Switch
                    key={sf.key}
                    size="sm"
                    isSelected={Boolean(thresholds[sf.key])}
                    onChange={(checked) =>
                      setThresholds((prev) => ({ ...prev, [sf.key]: checked }))
                    }
                  >
                    <Switch.Content className="flex flex-row items-center gap-2.5">
                      <Switch.Control>
                        <Switch.Thumb />
                      </Switch.Control>
                      <Label className="text-xs font-normal text-foreground">{sf.label}</Label>
                    </Switch.Content>
                  </Switch>
                ))}
              </div>
            )}
          </div>
        ))}

        <Separator />

        <div className="space-y-2.5">
          <div className="flex items-center gap-1.5 text-xs font-semibold text-foreground">
            <BellRing className="h-3.5 w-3.5 stroke-[1.75] text-foreground" />
            <span>每日定时报告推送开关</span>
          </div>
          <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2">
            {REPORT_SWITCH_FIELDS.map((sf) => (
              <Switch
                key={sf.key}
                size="sm"
                isSelected={Boolean(thresholds[sf.key])}
                onChange={(checked) =>
                  setThresholds((prev) => ({ ...prev, [sf.key]: checked }))
                }
              >
                <Switch.Content className="flex flex-row items-center gap-2.5">
                  <Switch.Control>
                    <Switch.Thumb />
                  </Switch.Control>
                  <Label className="text-xs font-normal text-foreground">{sf.label}</Label>
                </Switch.Content>
              </Switch>
            ))}
          </div>
        </div>
      </Card.Content>
    </Card>
  );
}
