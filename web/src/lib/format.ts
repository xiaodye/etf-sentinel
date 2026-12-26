import type { MainFlowStatus, RealtimeQuote } from "../types/api";

export const STALE_FLOW_BADGE_CLASS =
  "text-[10px] font-normal text-[#d97706] dark:text-[#e5a93c]";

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

export interface MainFlowDisplay {
  text: string;
  colorCls: string;
  staleLabel: string;
  title: string;
}

/** 统一主力资金流三态展示：live 实时红绿 / stale 当日保留值标注已过期 / unavailable 显示 -- */
export function describeMainFlowYi(
  yi: number | null | undefined,
  status?: MainFlowStatus,
  digits = 2,
  suffix = "",
  updatedAt = ""
): MainFlowDisplay {
  if (yi === null || yi === undefined || status === "unavailable") {
    return {
      text: "--",
      colorCls: "text-muted",
      staleLabel: "",
      title: "主力资金流不可用（东财未连通）",
    };
  }
  if (status === "stale") {
    const cutoff = updatedAt ? updatedAt.slice(0, 5) : "";
    return {
      text: fmtSigned(yi, digits, suffix),
      colorCls: `${ashareTextClass(yi)} opacity-80`,
      staleLabel: cutoff ? `已过期 ${cutoff}` : "已过期",
      title: updatedAt ? `东财熔断中，展示当日最后有效值（截至 ${updatedAt}）` : "东财熔断中，展示当日最后有效值",
    };
  }
  return {
    text: fmtSigned(yi, digits, suffix),
    colorCls: ashareTextClass(yi),
    staleLabel: "",
    title: updatedAt ? `东财主力流更新于 ${updatedAt}` : "",
  };
}

export function formatDirectionCn(dir: string): string {
  if (dir === "BUY") return "护盘";
  if (dir === "SELL") return "派发";
  return "分歧";
}

export function yuanToNullableYi(yuan: number | null | undefined): number | null {
  return yuan === null || yuan === undefined ? null : yuan / 1e8;
}

export function describeQuoteMainFlow(
  q: Pick<RealtimeQuote, "main_net_inflow" | "main_flow_status" | "main_flow_updated_at">,
  digits = 2,
  suffix = ""
): MainFlowDisplay {
  return describeMainFlowYi(
    yuanToNullableYi(q.main_net_inflow),
    q.main_flow_status,
    digits,
    suffix,
    q.main_flow_updated_at
  );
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
    return dir === "SELL" ? "强共振 · 派发" : dir === "BUY" ? "强共振 · 护盘" : "强共振 · 分歧";
  }
  if (level === "WARN") {
    return dir === "SELL" ? "单只异动 · 偏卖" : dir === "BUY" ? "单只异动 · 偏买" : "单只异动";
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
      label: direction === "SELL" ? "极速共振 · 跳水" : "极速共振 · 急拉",
      track: "fast",
      chipColor: directionChipColor(direction),
    };
  }
  if (category === "FAST_SINGLE" || signalTrack === "fast") {
    return {
      label: direction === "SELL" ? "极速跳水" : direction === "BUY" ? "极速急拉" : "极速异动",
      track: "fast",
      chipColor: directionChipColor(direction),
    };
  }
  if (category === "GROUP_RESONANCE" || category === "CROSS_RESONANCE") {
    return {
      label: category === "CROSS_RESONANCE" ? "全池放量共振" : "同指放量共振",
      track: "volume",
      chipColor: directionChipColor(direction),
    };
  }
  return {
    label: "放量异动",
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
