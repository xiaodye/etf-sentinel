import type { GroupSummary } from "../types/api";

export const CORE_DISPLAY_GROUPS: ReadonlySet<string> = new Set([
  "HS300",
  "SSE50",
  "CSI500",
  "CSI1000",
  "CHINEXT",
  "STAR50",
]);

export const OTHER_GROUP_KEY = "OTHER";
export const OTHER_GROUP_LABEL = "其他";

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
 */
export function aggregateDisplayGroups(groups: GroupSummary[]): GroupSummary[] {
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
  let weightedBenchPctSum = 0;
  let weightedPremSum = 0;

  let strongBuy = 0;
  let strongSell = 0;
  let warnBuy = 0;
  let warnSell = 0;

  for (const g of others) {
    const cnt = Number(g.etf_count || 0);
    const weight = Math.max(1, cnt);
    const sCnt = Number(g.active_strong || 0);
    const wCnt = Number(g.active_warn || 0);
    etfCount += cnt;
    activeWarn += wCnt;
    activeStrong += sCnt;
    totalAmountYi += Number(g.total_amount_yi || 0);
    weightedBenchPctSum += Number(g.benchmark_pct || 0) * weight;
    weightedPremSum += Number(g.avg_rel_premium_pct || 0) * weight;

    if (sCnt > 0) {
      if (g.direction_bias === "BUY") strongBuy += sCnt;
      else if (g.direction_bias === "SELL") strongSell += sCnt;
    } else if (wCnt > 0) {
      if (g.direction_bias === "BUY") warnBuy += wCnt;
      else if (g.direction_bias === "SELL") warnSell += wCnt;
    }
  }

  let directionBias: GroupSummary["direction_bias"] = "NEUTRAL";
  if (strongBuy !== strongSell) {
    directionBias = strongBuy > strongSell ? "BUY" : "SELL";
  } else if (warnBuy !== warnSell) {
    directionBias = warnBuy > warnSell ? "BUY" : "SELL";
  }

  const otherSummary: GroupSummary = {
    group: OTHER_GROUP_KEY,
    benchmark_name: OTHER_GROUP_LABEL,
    benchmark_pct: etfCount > 0 ? Number((weightedBenchPctSum / etfCount).toFixed(2)) : 0,
    etf_count: etfCount,
    active_warn: activeWarn,
    active_strong: activeStrong,
    total_amount_yi: Number(totalAmountYi.toFixed(2)),
    avg_rel_premium_pct: etfCount > 0 ? Number((weightedPremSum / etfCount).toFixed(2)) : 0,
    direction_bias: directionBias,
  };

  return [...core, otherSummary];
}
