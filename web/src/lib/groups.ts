import type { GroupSummary, PremiumSource, RealtimeQuote } from "../types/api";
import { getEffectivePremium } from "./format.ts";

export type CoreDisplayGroupKey =
  | "HS300"
  | "SSE50"
  | "CSI500"
  | "CSI1000"
  | "CHINEXT"
  | "STAR50";

export type DisplayGroupKey = CoreDisplayGroupKey | "OTHER";

export interface DisplayGroupMeta {
  key: DisplayGroupKey;
  label: string;
}

export const OTHER_GROUP_KEY: DisplayGroupKey = "OTHER";
export const OTHER_GROUP_LABEL = "其他";

export const DISPLAY_GROUPS: readonly DisplayGroupMeta[] = [
  { key: "HS300", label: "沪深300" },
  { key: "SSE50", label: "上证50" },
  { key: "CSI500", label: "中证500" },
  { key: "CSI1000", label: "中证1000" },
  { key: "CHINEXT", label: "创业板指" },
  { key: "STAR50", label: "科创50" },
  { key: "OTHER", label: "其他宽基" },
];

export const CORE_DISPLAY_GROUPS: ReadonlySet<string> = new Set(
  DISPLAY_GROUPS.filter((g) => g.key !== OTHER_GROUP_KEY).map((g) => g.key)
);

export function resolveDisplayGroup(indexGroup: string): DisplayGroupKey {
  if (CORE_DISPLAY_GROUPS.has(indexGroup)) {
    return indexGroup as CoreDisplayGroupKey;
  }
  return OTHER_GROUP_KEY;
}

export interface GroupedBucket<T> {
  meta: DisplayGroupMeta;
  items: T[];
}

export function groupByDisplayGroup<T>(
  items: readonly T[],
  getIndexGroup: (item: T) => string
): GroupedBucket<T>[] {
  const buckets = new Map<DisplayGroupKey, T[]>();
  for (const item of items) {
    const key = resolveDisplayGroup(getIndexGroup(item));
    const list = buckets.get(key);
    if (list) {
      list.push(item);
    } else {
      buckets.set(key, [item]);
    }
  }

  const result: GroupedBucket<T>[] = [];
  for (const meta of DISPLAY_GROUPS) {
    const bucketItems = buckets.get(meta.key);
    if (bucketItems && bucketItems.length > 0) {
      result.push({ meta, items: bucketItems });
    }
  }
  return result;
}

export function getDefaultIndexGroupForDisplayGroup(
  displayKey: DisplayGroupKey,
  availableGroups: readonly string[]
): string {
  if (displayKey !== OTHER_GROUP_KEY) {
    return displayKey;
  }
  const firstOther = availableGroups.find((g) => !CORE_DISPLAY_GROUPS.has(g));
  return firstOther || "SZ100";
}

export function isOtherSubGroup(group: string): boolean {
  return (
    Boolean(group) &&
    group !== "ALL" &&
    group !== OTHER_GROUP_KEY &&
    !CORE_DISPLAY_GROUPS.has(group)
  );
}

/**
 * 将后端返回的各指数分组汇总为顶部热力条展示结构：
 * 保留 6 大核心宽基分组，将其余零散宽基（如 SZ100/SSE180/SSE180FIN/CSI800/MSCIA50）聚合为「其他」一组。
 * 若传入 quotes，则直接从成员行情精确聚合有效标的的平均相对溢价与 STRONG/WARN 净票数方向。
 */
export function aggregateDisplayGroups(
  groups: GroupSummary[],
  quotes: RealtimeQuote[] = []
): GroupSummary[] {
  const core: GroupSummary[] = [];
  const others: GroupSummary[] = [];

  for (const g of groups) {
    if (CORE_DISPLAY_GROUPS.has(g.group)) {
      core.push(g);
    } else {
      others.push(g);
    }
  }

  if (!others.length) return core;

  let etfCount = 0;
  let activeWarn = 0;
  let activeStrong = 0;
  let totalAmountYi = 0;
  let totalEstFlowYi = 0;
  let weightedBenchPctSum = 0;
  let weightedPremSum = 0;
  let weightedIopvPremSum = 0;

  for (const g of others) {
    const cnt = Number(g.etf_count || 0);
    const weight = Math.max(1, cnt);
    etfCount += cnt;
    activeWarn += Number(g.active_warn || 0);
    activeStrong += Number(g.active_strong || 0);
    totalAmountYi += Number(g.total_amount_yi || 0);
    totalEstFlowYi += Number(g.est_intraday_net_flow_yi || 0);
    weightedBenchPctSum += Number(g.benchmark_pct || 0) * weight;
    weightedPremSum += Number(g.avg_rel_premium_pct || 0) * weight;
    weightedIopvPremSum +=
      Number(g.avg_iopv_premium_pct ?? g.avg_rel_premium_pct ?? 0) * weight;
  }

  const otherQuotes = quotes.filter((q) => isOtherSubGroup(q.index_group));
  let avgRelPremPct = etfCount > 0 ? Number((weightedPremSum / etfCount).toFixed(2)) : 0;
  let avgIopvPremPct =
    etfCount > 0 ? Number((weightedIopvPremSum / etfCount).toFixed(2)) : 0;
  let avgIopvPremSource: PremiumSource = others.some(
    (g) => g.avg_iopv_premium_source === "iopv"
  )
    ? "iopv"
    : "index_proxy";
  let directionBias: GroupSummary["direction_bias"] = "NEUTRAL";

  if (otherQuotes.length > 0) {
    let validPremSum = 0;
    let validEffPremSum = 0;
    let validPremCnt = 0;
    let iopvCnt = 0;
    let strongNet = 0;
    let warnNet = 0;

    for (const q of otherQuotes) {
      if (Number(q.price || 0) > 0) {
        const eff = getEffectivePremium(q);
        validPremSum += Number(q.rel_premium_pct || 0);
        validEffPremSum += eff.value;
        validPremCnt += 1;
        if (eff.isIopv) iopvCnt += 1;
      }
      if (q.signal_level === "STRONG") {
        if (q.signal_direction === "BUY") strongNet += 1;
        else if (q.signal_direction === "SELL") strongNet -= 1;
      } else if (q.signal_level === "WARN") {
        if (q.signal_direction === "BUY") warnNet += 1;
        else if (q.signal_direction === "SELL") warnNet -= 1;
      }
    }

    avgRelPremPct = validPremCnt > 0 ? Number((validPremSum / validPremCnt).toFixed(2)) : 0;
    avgIopvPremPct =
      validPremCnt > 0 ? Number((validEffPremSum / validPremCnt).toFixed(2)) : 0;
    avgIopvPremSource = iopvCnt > 0 ? "iopv" : "index_proxy";
    if (strongNet !== 0) {
      directionBias = strongNet > 0 ? "BUY" : "SELL";
    } else if (warnNet !== 0) {
      directionBias = warnNet > 0 ? "BUY" : "SELL";
    }
  } else {
    let netBias = 0;
    for (const g of others) {
      if (g.direction_bias === "BUY") netBias += 1;
      else if (g.direction_bias === "SELL") netBias -= 1;
    }
    if (netBias !== 0) {
      directionBias = netBias > 0 ? "BUY" : "SELL";
    }
  }

  const otherSummary: GroupSummary = {
    group: OTHER_GROUP_KEY,
    benchmark_name: OTHER_GROUP_LABEL,
    benchmark_pct: etfCount > 0 ? Number((weightedBenchPctSum / etfCount).toFixed(2)) : 0,
    etf_count: etfCount,
    active_warn: activeWarn,
    active_strong: activeStrong,
    total_amount_yi: Number(totalAmountYi.toFixed(2)),
    est_intraday_net_flow_yi: Number(totalEstFlowYi.toFixed(2)),
    avg_rel_premium_pct: avgRelPremPct,
    avg_iopv_premium_pct: avgIopvPremPct,
    avg_iopv_premium_source: avgIopvPremSource,
    direction_bias: directionBias,
  };

  return [...core, otherSummary];
}
