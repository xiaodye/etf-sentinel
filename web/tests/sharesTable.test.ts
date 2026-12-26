import { describe, it } from "node:test";
import assert from "node:assert/strict";
import {
  DEFAULT_SHARE_SORT,
  buildGroupedShareBuckets,
  nextShareSortState,
  normalizeShareRows,
  sortShareRows,
} from "../src/lib/sharesTable.ts";
import type { MissingShareWatchlistItem, ShareBreakdownRow } from "../src/types/api";

function makeRow(
  overrides: Partial<ShareBreakdownRow> & { code: string; index_group: string }
): ShareBreakdownRow {
  return {
    trade_date: "2026-12-25",
    name: `ETF-${overrides.code}`,
    exchange: "SH",
    total_shares_wan: 100000,
    share_change_wan: 1000,
    close_price: 4.0,
    pct_chg: 0.5,
    turnover_yi: 10.0,
    est_net_flow_yi: 4.0,
    delta_status: "ok",
    source: "SSE",
    ...overrides,
  };
}

describe("official shares table normalization, grouping, subtotals, and tri-state sorting", () => {
  it("cycles tri-state sort cleanly: desc -> asc -> reset to default est_net_flow_yi desc", () => {
    assert.deepEqual(DEFAULT_SHARE_SORT, {
      field: "est_net_flow_yi",
      direction: "desc",
    });

    // Clicking a non-default column goes desc -> asc -> default
    const s1 = nextShareSortState(DEFAULT_SHARE_SORT, "turnover_yi");
    assert.deepEqual(s1, { field: "turnover_yi", direction: "desc" });

    const s2 = nextShareSortState(s1, "turnover_yi");
    assert.deepEqual(s2, { field: "turnover_yi", direction: "asc" });

    const s3 = nextShareSortState(s2, "turnover_yi");
    assert.deepEqual(s3, DEFAULT_SHARE_SORT);

    // Clicking the default column immediately flips to asc, then back to default
    const d1 = nextShareSortState(DEFAULT_SHARE_SORT, "est_net_flow_yi");
    assert.deepEqual(d1, { field: "est_net_flow_yi", direction: "asc" });

    const d2 = nextShareSortState(d1, "est_net_flow_yi");
    assert.deepEqual(d2, DEFAULT_SHARE_SORT);
  });

  it("sorts all 6 sortable columns in both desc and asc while sinking null, zero-price, and missing rows", () => {
    const breakdown: ShareBreakdownRow[] = [
      makeRow({
        code: "510300",
        index_group: "HS300",
        total_shares_wan: 900000,
        share_change_wan: -6000,
        est_net_flow_yi: -2.5,
        close_price: 4.1,
        pct_chg: -0.4,
        turnover_yi: 30,
      }),
      makeRow({
        code: "510310",
        index_group: "HS300",
        total_shares_wan: 400000,
        share_change_wan: 32000,
        est_net_flow_yi: 12.8,
        close_price: 4.0,
        pct_chg: 1.2,
        turnover_yi: 18,
      }),
      makeRow({
        code: "510330",
        index_group: "HS300",
        total_shares_wan: 700000,
        share_change_wan: null,
        est_net_flow_yi: null,
        delta_status: "first",
        close_price: 0,
        pct_chg: 0,
        turnover_yi: 99,
      }),
    ];
    const missing: MissingShareWatchlistItem[] = [
      { code: "159919", name: "沪深300ETF嘉实", exchange: "SZ", index_group: "HS300" },
    ];
    const rows = normalizeShareRows(breakdown, missing);

    // est_net_flow_yi desc / asc
    assert.deepEqual(
      sortShareRows(rows, { field: "est_net_flow_yi", direction: "desc" }).map((r) => r.code),
      ["510310", "510300", "510330", "159919"]
    );
    assert.deepEqual(
      sortShareRows(rows, { field: "est_net_flow_yi", direction: "asc" }).map((r) => r.code),
      ["510300", "510310", "510330", "159919"]
    );

    // share_change_wan desc / asc
    assert.deepEqual(
      sortShareRows(rows, { field: "share_change_wan", direction: "desc" }).map((r) => r.code),
      ["510310", "510300", "510330", "159919"]
    );
    assert.deepEqual(
      sortShareRows(rows, { field: "share_change_wan", direction: "asc" }).map((r) => r.code),
      ["510300", "510310", "510330", "159919"]
    );

    // total_shares_wan desc / asc (510330 has valid total shares; missing still sinks)
    assert.deepEqual(
      sortShareRows(rows, { field: "total_shares_wan", direction: "desc" }).map((r) => r.code),
      ["510300", "510330", "510310", "159919"]
    );
    assert.deepEqual(
      sortShareRows(rows, { field: "total_shares_wan", direction: "asc" }).map((r) => r.code),
      ["510310", "510330", "510300", "159919"]
    );

    // turnover_yi desc / asc (510330 has close_price = 0 so its turnover_yi=99 is treated as invalid and sunk!)
    assert.deepEqual(
      sortShareRows(rows, { field: "turnover_yi", direction: "desc" }).map((r) => r.code),
      ["510300", "510310", "510330", "159919"]
    );
    assert.deepEqual(
      sortShareRows(rows, { field: "turnover_yi", direction: "asc" }).map((r) => r.code),
      ["510310", "510300", "510330", "159919"]
    );

    // pct_chg desc / asc (close_price <= 0 sinks before missing)
    assert.deepEqual(
      sortShareRows(rows, { field: "pct_chg", direction: "desc" }).map((r) => r.code),
      ["510310", "510300", "510330", "159919"]
    );
    assert.deepEqual(
      sortShareRows(rows, { field: "pct_chg", direction: "asc" }).map((r) => r.code),
      ["510300", "510310", "510330", "159919"]
    );

    // code desc / asc (missing still sinks below disclosed rows)
    assert.deepEqual(
      sortShareRows(rows, { field: "code", direction: "desc" }).map((r) => r.code),
      ["510330", "510310", "510300", "159919"]
    );
    assert.deepEqual(
      sortShareRows(rows, { field: "code", direction: "asc" }).map((r) => r.code),
      ["510300", "510310", "510330", "159919"]
    );
  });

  it("groups into canonical 7 groups, merges missing rows into their group, and computes exact subtotals with null when all invalid", () => {
    const breakdown: ShareBreakdownRow[] = [
      makeRow({
        code: "510300",
        index_group: "HS300",
        total_shares_wan: 900000,
        est_net_flow_yi: 15.25,
        turnover_yi: 42.3,
        close_price: 4.0,
      }),
      makeRow({
        code: "510310",
        index_group: "HS300",
        total_shares_wan: 600000,
        est_net_flow_yi: -3.1,
        turnover_yi: 12.7,
        close_price: 3.9,
      }),
      makeRow({
        code: "510050",
        index_group: "SSE50",
        total_shares_wan: 500000,
        est_net_flow_yi: null,
        delta_status: "gap",
        turnover_yi: 0,
        close_price: 0,
      }),
      makeRow({
        code: "510180",
        index_group: "SSE180",
        total_shares_wan: 120000,
        est_net_flow_yi: 1.5,
        turnover_yi: 3.2,
        close_price: 3.5,
      }),
    ];
    const missing: MissingShareWatchlistItem[] = [
      { code: "159919", name: "沪深300ETF嘉实", exchange: "SZ", index_group: "HS300" },
      { code: "159901", name: "深证100ETF易方达", exchange: "SZ", index_group: "SZ100" },
      { code: "159915", name: "创业板ETF易方达", exchange: "SZ", index_group: "CHINEXT" },
    ];

    const buckets = buildGroupedShareBuckets(
      normalizeShareRows(breakdown, missing),
      DEFAULT_SHARE_SORT
    );

    assert.deepEqual(
      buckets.map((b) => b.meta.key),
      ["HS300", "SSE50", "CHINEXT", "OTHER"]
    );

    // HS300: 2 present + 1 missing
    const hs300 = buckets[0];
    assert.equal(hs300.presentCount, 2);
    assert.equal(hs300.missingCount, 1);
    assert.equal(hs300.totalSharesYi, 150);
    assert.equal(hs300.estNetFlowYi, 12.15);
    assert.equal(hs300.turnoverYi, 55);
    assert.deepEqual(hs300.rows.map((r) => r.code), ["510300", "510310", "159919"]);

    // SSE50: 1 present with null net flow and 0 close price -> null flow & null turnover (NOT 0!)
    const sse50 = buckets[1];
    assert.equal(sse50.presentCount, 1);
    assert.equal(sse50.missingCount, 0);
    assert.equal(sse50.totalSharesYi, 50);
    assert.equal(sse50.estNetFlowYi, null);
    assert.equal(sse50.turnoverYi, null);

    // CHINEXT: only missing -> all subtotals null
    const chinext = buckets[2];
    assert.equal(chinext.presentCount, 0);
    assert.equal(chinext.missingCount, 1);
    assert.equal(chinext.totalSharesYi, null);
    assert.equal(chinext.estNetFlowYi, null);
    assert.equal(chinext.turnoverYi, null);

    // OTHER: combines SSE180 (present) + SZ100 (missing)
    const other = buckets[3];
    assert.equal(other.presentCount, 1);
    assert.equal(other.missingCount, 1);
    assert.equal(other.totalSharesYi, 12);
    assert.equal(other.estNetFlowYi, 1.5);
    assert.equal(other.turnoverYi, 3.2);
    assert.deepEqual(other.rows.map((r) => r.code), ["510180", "159901"]);
  });
});
