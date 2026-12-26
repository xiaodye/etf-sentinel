import { describe, it } from "node:test";
import assert from "node:assert/strict";
import {
  DISPLAY_GROUPS,
  getDefaultIndexGroupForDisplayGroup,
  groupByDisplayGroup,
  resolveDisplayGroup,
} from "../src/lib/groups.ts";

describe("7-group broad-base ETF taxonomy", () => {
  it("defines the 6 core groups in market-weight order followed by OTHER", () => {
    assert.deepEqual(
      DISPLAY_GROUPS.map((g) => g.key),
      ["HS300", "SSE50", "CSI500", "CSI1000", "CHINEXT", "STAR50", "OTHER"]
    );
    assert.deepEqual(
      DISPLAY_GROUPS.map((g) => g.label),
      ["沪深300", "上证50", "中证500", "中证1000", "创业板指", "科创50", "其他宽基"]
    );
  });

  it("maps core groups to themselves and non-core or custom groups to OTHER", () => {
    assert.equal(resolveDisplayGroup("HS300"), "HS300");
    assert.equal(resolveDisplayGroup("STAR50"), "STAR50");
    assert.equal(resolveDisplayGroup("SZ100"), "OTHER");
    assert.equal(resolveDisplayGroup("MSCIA50"), "OTHER");
    assert.equal(resolveDisplayGroup("CUSTOM_A500"), "OTHER");
    assert.equal(resolveDisplayGroup(""), "OTHER");
  });

  it("groups items in canonical 7-group order, omits empty groups, and preserves item order", () => {
    const items = [
      { code: "560050", index_group: "MSCIA50" },
      { code: "510500", index_group: "CSI500" },
      { code: "510300", index_group: "HS300" },
      { code: "159901", index_group: "SZ100" },
      { code: "510310", index_group: "HS300" },
      { code: "512050", index_group: "A500" },
    ];

    const grouped = groupByDisplayGroup(items, (it) => it.index_group);
    assert.deepEqual(
      grouped.map((g) => g.meta.key),
      ["HS300", "CSI500", "OTHER"]
    );
    assert.deepEqual(
      grouped[0].items.map((it) => it.code),
      ["510300", "510310"]
    );
    assert.deepEqual(
      grouped[1].items.map((it) => it.code),
      ["510500"]
    );
    assert.deepEqual(
      grouped[2].items.map((it) => it.code),
      ["560050", "159901", "512050"]
    );
  });

  it("resolves default index_group when adding a new ETF inside a display group", () => {
    const available = ["HS300", "SSE50", "CSI500", "SZ100", "SSE180"];
    assert.equal(getDefaultIndexGroupForDisplayGroup("CSI500", available), "CSI500");
    assert.equal(getDefaultIndexGroupForDisplayGroup("OTHER", available), "SZ100");
    assert.equal(getDefaultIndexGroupForDisplayGroup("OTHER", ["HS300", "SSE50"]), "SZ100");
  });
});
