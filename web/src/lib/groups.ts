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

  let mainSum = 0;
  let liveCount = 0;
  let staleCount = 0;
  const liveTimes: string[] = [];
  const staleTimes: string[] = [];

  for (const g of others) {
    const cnt = Number(g.etf_count || 0);
    etfCount += cnt;
    activeWarn += Number(g.active_warn || 0);
    activeStrong += Number(g.active_strong || 0);
    totalAmountYi += Number(g.total_amount_yi || 0);
    weightedBenchPctSum += Number(g.benchmark_pct || 0) * Math.max(1, cnt);

    if (g.total_main_yi !== null && g.total_main_yi !== undefined) {
      mainSum += Number(g.total_main_yi);
      if (g.main_flow_status === "stale") {
        staleCount += 1;
        if (g.main_flow_updated_at) staleTimes.push(g.main_flow_updated_at);
      } else if (g.main_flow_status === "live") {
        liveCount += 1;
        if (g.main_flow_updated_at) liveTimes.push(g.main_flow_updated_at);
      }
    }
  }

  const totalMainYi = liveCount > 0 || staleCount > 0 ? Number(mainSum.toFixed(2)) : null;
  let mainFlowStatus: GroupSummary["main_flow_status"] = "unavailable";
  let mainFlowUpdatedAt = "";
  let directionBias: GroupSummary["direction_bias"] = "NEUTRAL";

  if (totalMainYi !== null) {
    if (staleCount > 0) {
      mainFlowStatus = "stale";
      mainFlowUpdatedAt = staleTimes.sort()[0] || "";
    } else {
      mainFlowStatus = "live";
      mainFlowUpdatedAt = liveTimes.sort()[liveTimes.length - 1] || "";
    }
    if (totalMainYi > 1.0) directionBias = "BUY";
    else if (totalMainYi < -1.0) directionBias = "SELL";
  }

  const otherSummary: GroupSummary = {
    group: OTHER_GROUP_KEY,
    benchmark_name: OTHER_GROUP_LABEL,
    benchmark_pct: etfCount > 0 ? Number((weightedBenchPctSum / etfCount).toFixed(2)) : 0,
    etf_count: etfCount,
    active_warn: activeWarn,
    active_strong: activeStrong,
    total_amount_yi: Number(totalAmountYi.toFixed(2)),
    total_main_yi: totalMainYi,
    main_flow_status: mainFlowStatus,
    main_flow_updated_at: mainFlowUpdatedAt,
    direction_bias: directionBias,
  };

  return [...core, otherSummary];
}
