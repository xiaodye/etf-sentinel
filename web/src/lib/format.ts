import type { ActionPattern, RadarAttribution, RealtimeQuote } from "../types/api";

export function fmtSigned(v: number | null | undefined, digits = 2, suffix = ""): string {
  const n = Number(v || 0);
  const s = n > 0 ? `+${n.toFixed(digits)}` : n.toFixed(digits);
  return `${s}${suffix}`;
}

/** A股红涨绿跌语义色（适配哑光石墨色阶） */
export function ashareTextClass(v: number | null | undefined): string {
  const n = Number(v || 0);
  if (n > 0) return "text-[#dc2626] dark:text-[#e5484d]";
  if (n < 0) return "text-[#16a34a] dark:text-[#4cc38a]";
  return "text-muted";
}

export function ashareBgClass(v: number | null | undefined): string {
  const n = Number(v || 0);
  if (n > 0) return "bg-[#dc2626]/10 text-[#dc2626] dark:bg-[#e5484d]/10 dark:text-[#e5484d] border-[#dc2626]/25 dark:border-[#e5484d]/25";
  if (n < 0) return "bg-[#16a34a]/10 text-[#16a34a] dark:bg-[#4cc38a]/10 dark:text-[#4cc38a] border-[#16a34a]/25 dark:border-[#4cc38a]/25";
  return "bg-surface-secondary text-muted border-border";
}

export function formatDirectionCn(dir: string): string {
  if (dir === "BUY") return "护盘";
  if (dir === "SELL") return "派发";
  return "分歧";
}

export const ACTION_PATTERN_LABELS: Record<ActionPattern, string> = {
  SWEEP_BUY: "扫货急拉",
  SUPPORT_ABSORB: "放量托底",
  DUMP_SELL: "派发急跌",
  CAP_PRESSURE: "放量压盘",
  DIVERGENCE: "巨量分歧",
};

export function formatActionPattern(pattern: string | null | undefined): string {
  if (!pattern) return "";
  return ACTION_PATTERN_LABELS[pattern as ActionPattern] || pattern;
}

export const ATTRIBUTION_LABELS: Record<RadarAttribution, string> = {
  NATIONAL_TEAM_LED: "国家队ETF主导",
  FUTURES_LED: "期指/宏观主导",
  SENTIMENT_PULSE: "情绪/消息脉冲",
};

export function formatAttribution(attr: string | null | undefined): string {
  if (!attr) return "";
  return ATTRIBUTION_LABELS[attr as RadarAttribution] || attr;
}

export function attributionChipColor(
  attr: string | null | undefined
): "danger" | "accent" | "warning" | "default" {
  if (attr === "NATIONAL_TEAM_LED") return "danger";
  if (attr === "FUTURES_LED") return "accent";
  if (attr === "SENTIMENT_PULSE") return "warning";
  return "default";
}

export function actionPatternChipColor(
  pattern: string | null | undefined
): "danger" | "success" | "warning" | "default" {
  if (pattern === "SWEEP_BUY" || pattern === "SUPPORT_ABSORB") return "danger";
  if (pattern === "DUMP_SELL" || pattern === "CAP_PRESSURE") return "success";
  if (pattern === "DIVERGENCE") return "warning";
  return "default";
}

export interface EffectivePremiumInfo {
  value: number;
  isIopv: boolean;
  sourceLabel: "IOPV" | "代理";
}

export function getEffectivePremium(
  q: Pick<
    RealtimeQuote,
    "effective_premium_pct" | "iopv_premium_pct" | "rel_premium_pct" | "premium_source"
  >
): EffectivePremiumInfo {
  const isIopv = q.premium_source === "iopv" && q.iopv_premium_pct != null;
  const value =
    typeof q.effective_premium_pct === "number"
      ? q.effective_premium_pct
      : isIopv
        ? Number(q.iopv_premium_pct)
        : Number(q.rel_premium_pct || 0);
  return {
    value,
    isIopv,
    sourceLabel: isIopv ? "IOPV" : "代理",
  };
}

export interface VolRatioDisplay {
  text: string;
  colorCls: string;
  title: string;
}

/** 统一 5m 量比展示：当可用历史基线不足 3 日且量比为 0 时提示「基线不足(Nd)」而非误导性 0.00x */
export function describeVolRatio5m(
  q: Pick<RealtimeQuote, "vol_ratio_5m" | "baseline_days_count">
): VolRatioDisplay {
  const ratio = Number(q.vol_ratio_5m || 0);
  const days = q.baseline_days_count;
  if (typeof days === "number" && days < 3 && ratio === 0) {
    return {
      text: `基线不足(${days}d)`,
      colorCls: "text-[#d97706] dark:text-[#e5a93c]",
      title: `当前仅有 ${days} 个交易日历史分时基线（需 ≥ 3 日），量比暂不可用`,
    };
  }
  return {
    text: `${ratio.toFixed(2)}x`,
    colorCls:
      ratio >= 3
        ? "text-[#dc2626] dark:text-[#e5484d]"
        : ratio >= 2
          ? "text-[#d97706] dark:text-[#e5a93c]"
          : "",
    title: "",
  };
}

export function formatAlertBadge(level: string, dir: string): string {
  if (level === "HEALTH") return "系统健康";
  if (level === "STRONG") {
    return dir === "SELL" ? "强异动 · 急跌" : dir === "BUY" ? "强异动 · 急拉" : "强异动 · 分歧";
  }
  if (level === "WARN") {
    return dir === "SELL" ? "极速雷达 · 跳水" : dir === "BUY" ? "极速雷达 · 急拉" : "单只异动";
  }
  return "平稳";
}

export interface SignalVisualStyle {
  textCls: string;
  leftAccentCls: string;
  chipColor: "danger" | "success" | "warning" | "default";
  toastKind: "danger" | "success" | "warning" | "info";
}

export interface AlertCategoryBadge {
  label: string;
  track: "fast" | "volume" | "system";
  chipColor: "danger" | "success" | "warning" | "default";
}

function directionChipColor(direction: string): "danger" | "success" | "warning" {
  return direction === "SELL" ? "success" : direction === "BUY" ? "danger" : "warning";
}

/** 统一收敛双轨告警来源标签：区分极速急拉/急跌、极速共振、放量异动、放量共振与系统健康 */
export function describeAlertCategory(
  category: string,
  direction: string,
  metrics?: Record<string, unknown>
): AlertCategoryBadge {
  const signalTrack = metrics?.signal_track;
  if (category === "SYSTEM") {
    return { label: "系统健康", track: "system", chipColor: "default" };
  }
  if (category === "FAST_RESONANCE") {
    return {
      label: direction === "SELL" ? "极速雷达 · 共振跳水" : "极速雷达 · 共振急拉",
      track: "fast",
      chipColor: directionChipColor(direction),
    };
  }
  if (category === "FAST_SINGLE" || signalTrack === "fast") {
    return {
      label: direction === "SELL" ? "极速雷达 · 跳水" : direction === "BUY" ? "极速雷达 · 急拉" : "极速雷达",
      track: "fast",
      chipColor: directionChipColor(direction),
    };
  }
  if (category === "GROUP_RESONANCE" || category === "CROSS_RESONANCE") {
    return {
      label: category === "CROSS_RESONANCE" ? "国家队指纹 · 跨组共振" : "国家队指纹 · 同组共振",
      track: "volume",
      chipColor: directionChipColor(direction),
    };
  }
  return {
    label: "国家队指纹",
    track: "volume",
    chipColor: "warning",
  };
}

export interface AlertShortMetrics {
  pct30s: number | null;
  pct60s: number | null;
  volRatio: number | null;
  volRatioLabel: string;
}

function readNum(obj: Record<string, unknown>, key: string): number | null {
  const v = obj[key];
  return typeof v === "number" && Number.isFinite(v) ? v : null;
}

/** 从单只或共振告警 metrics 中统一提取短窗涨跌幅与量比（兼容单只 5m 兜底与共振 items 聚合） */
export function extractAlertShortMetrics(
  metrics: Record<string, unknown> | undefined
): AlertShortMetrics {
  const m = metrics || {};
  const pct30s = readNum(m, "pct_30s") ?? readNum(m, "avg_pct_30s");
  const pct60s = readNum(m, "pct_60s") ?? readNum(m, "avg_pct_60s");

  const vr30s = readNum(m, "vol_ratio_30s") ?? 0;
  const vr1m = readNum(m, "vol_ratio_1m") ?? 0;
  const vr5m = readNum(m, "vol_ratio_5m") ?? 0;

  let volRatio: number | null = null;
  let volRatioLabel = "短时量比";

  if (vr30s > 0 || vr1m > 0) {
    volRatio = Math.max(vr30s, vr1m);
    volRatioLabel = "短时量比";
  } else if (vr5m > 0) {
    volRatio = vr5m;
    volRatioLabel = "5m量比";
  } else if (Array.isArray(m.items) && m.items.length > 0) {
    let maxShort = 0;
    let maxAny = 0;
    for (const rawItem of m.items) {
      if (!rawItem || typeof rawItem !== "object") continue;
      const item = rawItem as Record<string, unknown>;
      maxShort = Math.max(
        maxShort,
        readNum(item, "vol_ratio_30s") ?? 0,
        readNum(item, "vol_ratio_1m") ?? 0
      );
      maxAny = Math.max(
        maxAny,
        readNum(item, "vol_ratio") ?? 0,
        readNum(item, "vol_ratio_5m") ?? 0
      );
    }
    if (maxShort > 0) {
      volRatio = maxShort;
      volRatioLabel = "最高短时量比";
    } else if (maxAny > 0) {
      volRatio = maxAny;
      volRatioLabel = "最高量比";
    }
  }

  return {
    pct30s: pct30s !== null && pct30s !== 0 ? pct30s : null,
    pct60s: pct60s !== null && pct60s !== 0 ? pct60s : null,
    volRatio,
    volRatioLabel,
  };
}

/** 统一收敛 STRONG/WARN/HEALTH × BUY/SELL 的红涨护盘 / 绿跌派发 / 橙色异动语义样式 */
export function getSignalVisualStyle(level: string, direction: string): SignalVisualStyle {
  if (level === "STRONG") {
    if (direction === "SELL") {
      return {
        textCls: "text-[#16a34a] dark:text-[#4cc38a]",
        leftAccentCls: "border-l-[#16a34a] dark:border-l-[#4cc38a]",
        chipColor: "success",
        toastKind: "success",
      };
    }
    return {
      textCls: "text-[#dc2626] dark:text-[#e5484d]",
      leftAccentCls: "border-l-[#dc2626] dark:border-l-[#e5484d]",
      chipColor: "danger",
      toastKind: "danger",
    };
  }
  if (level === "WARN") {
    return {
      textCls: "text-[#d97706] dark:text-[#e5a93c]",
      leftAccentCls: "border-l-[#d97706] dark:border-l-[#e5a93c]",
      chipColor: "warning",
      toastKind: "warning",
    };
  }
  return {
    textCls: "text-muted",
    leftAccentCls: "border-l-foreground/40",
    chipColor: "default",
    toastKind: "info",
  };
}
