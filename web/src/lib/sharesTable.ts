import type { MissingShareWatchlistItem, ShareBreakdownRow } from "../types/api";
import { groupByDisplayGroup, type DisplayGroupMeta } from "./groups.ts";

export type ShareSortField =
  | "code"
  | "total_shares_wan"
  | "share_change_wan"
  | "est_net_flow_yi"
  | "turnover_yi"
  | "pct_chg";

export type SortDirection = "desc" | "asc";

export interface ShareSortState {
  field: ShareSortField;
  direction: SortDirection;
  isDefault: boolean;
}

export const DEFAULT_SHARE_SORT: ShareSortState = {
  field: "est_net_flow_yi",
  direction: "desc",
  isDefault: true,
};

export type NormalizedShareRow =
  | {
      kind: "present";
      code: string;
      name: string;
      exchange: string;
      index_group: string;
      row: ShareBreakdownRow;
    }
  | {
      kind: "missing";
      code: string;
      name: string;
      exchange: string;
      index_group: string;
      item: MissingShareWatchlistItem;
    };

export interface ShareGroupBucket {
  meta: DisplayGroupMeta;
  rows: NormalizedShareRow[];
  presentCount: number;
  missingCount: number;
  totalSharesYi: number | null;
  estNetFlowYi: number | null;
  turnoverYi: number | null;
}

export function normalizeShareRows(
  breakdown: readonly ShareBreakdownRow[],
  missingItems: readonly MissingShareWatchlistItem[]
): NormalizedShareRow[] {
  const presentRows: NormalizedShareRow[] = breakdown.map((row) => ({
    kind: "present",
    code: row.code,
    name: row.name,
    exchange: row.exchange,
    index_group: row.index_group,
    row,
  }));
  const missingRows: NormalizedShareRow[] = missingItems.map((item) => ({
    kind: "missing",
    code: item.code,
    name: item.name,
    exchange: item.exchange,
    index_group: item.index_group,
    item,
  }));
  return [...presentRows, ...missingRows];
}

export function nextShareSortState(
  current: ShareSortState,
  clickedField: ShareSortField
): ShareSortState {
  if (clickedField !== current.field) {
    return { field: clickedField, direction: "desc", isDefault: false };
  }
  if (current.isDefault) {
    return { field: current.field, direction: "asc", isDefault: false };
  }
  if (current.direction === "desc") {
    return { field: current.field, direction: "asc", isDefault: false };
  }
  return DEFAULT_SHARE_SORT;
}

function getSortValue(
  entry: NormalizedShareRow,
  field: ShareSortField
): number | string | null {
  if (entry.kind === "missing") return null;
  const r = entry.row;
  switch (field) {
    case "code":
      return r.code;
    case "total_shares_wan":
      return Number.isFinite(r.total_shares_wan) ? r.total_shares_wan : null;
    case "share_change_wan":
      return typeof r.share_change_wan === "number" && Number.isFinite(r.share_change_wan)
        ? r.share_change_wan
        : null;
    case "est_net_flow_yi":
      return typeof r.est_net_flow_yi === "number" && Number.isFinite(r.est_net_flow_yi)
        ? r.est_net_flow_yi
        : null;
    case "turnover_yi":
      return r.close_price > 0 && Number.isFinite(r.turnover_yi) ? r.turnover_yi : null;
    case "pct_chg":
      return r.close_price > 0 && Number.isFinite(r.pct_chg) ? r.pct_chg : null;
  }
}

export function sortShareRows(
  rows: readonly NormalizedShareRow[],
  sort: ShareSortState
): NormalizedShareRow[] {
  const dirFactor = sort.direction === "asc" ? 1 : -1;
  return [...rows].sort((a, b) => {
    const va = getSortValue(a, sort.field);
    const vb = getSortValue(b, sort.field);
    const aValid = va !== null;
    const bValid = vb !== null;

    if (aValid && !bValid) return -1;
    if (!aValid && bValid) return 1;

    if (!aValid && !bValid) {
      if (a.kind !== b.kind) {
        return a.kind === "present" ? -1 : 1;
      }
      return a.code.localeCompare(b.code);
    }

    if (typeof va === "string" && typeof vb === "string") {
      const cmp = va.localeCompare(vb) * dirFactor;
      return cmp !== 0 ? cmp : a.code.localeCompare(b.code);
    }

    const diff = ((va as number) - (vb as number)) * dirFactor;
    if (diff !== 0) return diff;
    return a.code.localeCompare(b.code);
  });
}

function round2(n: number): number {
  return Number(n.toFixed(2));
}

export function buildGroupedShareBuckets(
  rows: readonly NormalizedShareRow[],
  sort: ShareSortState
): ShareGroupBucket[] {
  const grouped = groupByDisplayGroup(rows, (entry) => entry.index_group);
  return grouped.map(({ meta, items }) => {
    let presentCount = 0;
    let missingCount = 0;
    let totalSharesWanSum = 0;
    let flowSum = 0;
    let validFlowCount = 0;
    let turnoverSum = 0;
    let validTurnoverCount = 0;

    for (const entry of items) {
      if (entry.kind === "missing") {
        missingCount += 1;
        continue;
      }
      presentCount += 1;
      const r = entry.row;
      if (Number.isFinite(r.total_shares_wan)) {
        totalSharesWanSum += r.total_shares_wan;
      }
      if (typeof r.est_net_flow_yi === "number" && Number.isFinite(r.est_net_flow_yi)) {
        flowSum += r.est_net_flow_yi;
        validFlowCount += 1;
      }
      if (r.close_price > 0 && Number.isFinite(r.turnover_yi)) {
        turnoverSum += r.turnover_yi;
        validTurnoverCount += 1;
      }
    }

    return {
      meta,
      rows: sortShareRows(items, sort),
      presentCount,
      missingCount,
      totalSharesYi: presentCount > 0 ? round2(totalSharesWanSum / 10000) : null,
      estNetFlowYi: validFlowCount > 0 ? round2(flowSum) : null,
      turnoverYi: validTurnoverCount > 0 ? round2(turnoverSum) : null,
    };
  });
}
