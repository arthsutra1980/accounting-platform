import { describe, expect, it } from "vitest";

import {
  CESS_PROBLEM,
  derivedRate,
  emptyStockItemForm,
  isCessRate,
  filterStock,
  formatQty,
  formatRate,
  formatValue,
  movementsHref,
  negativeBanner,
  newOpeningRow,
  openingProblem,
  openingStockInput,
  openingUnchanged,
  statusLabel,
  stockAccess,
  stockItemForm,
  stockItemInput,
  stockItemPatch,
  stockItemProblem,
} from "@/lib/stock";
import {
  S1_KEYBOARD,
  S1_MONITOR,
  S1_NEGATIVE,
  S6_OPENING,
} from "@/test/fixtures/stock";

describe("stock formatting (strings only)", () => {
  it("quantities drop trailing zeros and group en-IN", () => {
    expect(formatQty("12.000")).toBe("12");
    expect(formatQty("1500.500")).toBe("1,500.5");
    expect(formatQty("-2.000")).toBe("-2");
    expect(formatQty("0.000")).toBe("0");
    expect(formatQty("-0.000")).toBe("0");
    expect(formatQty(null)).toBe("—");
  });
  it("rates keep the server's 4 dp; values 2 dp", () => {
    expect(formatRate("9333.3333")).toBe("₹9,333.3333");
    expect(formatRate(null)).toBe("—");
    expect(formatValue("112000.00")).toBe("₹1,12,000.00");
  });
  it("status pill and banner text", () => {
    expect(statusLabel(S1_MONITOR)).toBe("OK");
    expect(statusLabel(S1_KEYBOARD)).toBe("Reorder < 50");
    expect(statusLabel(S1_NEGATIVE)).toBe("Below zero");
    expect(negativeBanner(1)).toBe("1 item is below zero — its closing value counts as ₹0.");
    expect(negativeBanner(3)).toBe("3 items are below zero — their closing value counts as ₹0.");
  });
  it("filters by name or HSN", () => {
    const all = [S1_MONITOR, S1_KEYBOARD];
    expect(filterStock(all, "wire")).toEqual([S1_KEYBOARD]);
    expect(filterStock(all, "8528")).toEqual([S1_MONITOR]);
    expect(filterStock(all, " ")).toEqual(all);
  });
  it("movements link", () => {
    expect(movementsHref("si-1")).toBe("/masters/stock/si-1");
    expect(movementsHref("si-1", { fy: "fy-1" })).toBe("/masters/stock/si-1?fy=fy-1");
  });
});

describe("stock permissions", () => {
  it("create = stock:write; edit/delete = masters:write; opening = periods:manage", () => {
    expect(stockAccess("accountant")).toEqual({ createItems: true, writeItems: true, setOpening: false });
    expect(stockAccess("finance_manager")).toEqual({ createItems: true, writeItems: true, setOpening: true });
    expect(stockAccess("data_entry_operator")).toEqual({ createItems: true, writeItems: false, setOpening: false });
    expect(stockAccess("auditor")).toEqual({ createItems: false, writeItems: false, setOpening: false });
  });
});

describe("item form", () => {
  it("S2 body leaves blanks out", () => {
    expect(
      stockItemInput({ name: "  Pen  ", unit: "BOX", hsn_sac: "", gst_rate: "12", reorder_level: "", group_id: "", cess_rate: "" })
    ).toEqual({ name: "Pen", unit: "BOX", gst_rate: "12" });
  });
  it("E-C4: cess % is validated, sent when typed, null when blank in a group, patched as changed", () => {
    expect(["", "0", "12", "12.5", "0.0001", "400", "400.0000"].every(isCessRate)).toBe(true);
    expect(["-1", "400.01", "401", "1e2", "12.12345", "abc"].some(isCessRate)).toBe(false);
    const base = { ...emptyStockItemForm(), name: "Coal", gst_rate: "5" };
    expect(stockItemInput({ ...base, cess_rate: " 12 " })).toMatchObject({ cess_rate: "12" });
    expect(stockItemInput(base)).not.toHaveProperty("cess_rate");
    expect(stockItemInput({ ...base, group_id: "g1" })).toMatchObject({ cess_rate: null });
    expect(stockItemProblem({ ...base, cess_rate: "500" })).toBe(CESS_PROBLEM);
    const withCess = { ...S1_MONITOR, cess_rate: "12.0000" };
    expect(stockItemForm(withCess).cess_rate).toBe("12");
    expect(stockItemPatch(withCess, stockItemForm(withCess))).toEqual({});
    expect(stockItemPatch(withCess, { ...stockItemForm(withCess), cess_rate: "" })).toEqual({ cess_rate: null });
  });
  it("S3 patch is only the changed keys; untouched = {}", () => {
    expect(stockItemPatch(S1_MONITOR, stockItemForm(S1_MONITOR))).toEqual({});
    expect(
      stockItemPatch(S1_MONITOR, { ...stockItemForm(S1_MONITOR), hsn_sac: "", reorder_level: "8" })
    ).toEqual({ hsn_sac: null, reorder_level: "8" });
  });
  it("problems", () => {
    const ok = stockItemForm(S1_MONITOR);
    expect(stockItemProblem(ok)).toBeNull();
    expect(stockItemProblem({ ...ok, name: " " })).toMatch(/name/);
    expect(stockItemProblem({ ...ok, name: "x".repeat(121) })).toMatch(/120/);
    expect(stockItemProblem({ ...ok, hsn_sac: "12345" })).toMatch(/4, 6 or 8/);
    expect(stockItemProblem({ ...ok, reorder_level: "-1" })).toMatch(/Reorder/);
  });
});

describe("opening stock editor", () => {
  it("derived rate is display-only value ÷ qty, 4 dp half-up", () => {
    expect(derivedRate("10", "90000.00")).toBe("9000.0000");
    expect(derivedRate("3", "1000")).toBe("333.3333");
    expect(derivedRate("3", "2000")).toBe("666.6667");
    expect(derivedRate("0", "10")).toBeNull();
    expect(derivedRate("", "10")).toBeNull();
  });
  it("problems: duplicates, qty > 0, value ≥ 0", () => {
    const a = newOpeningRow({ stock_item_id: "a", qty: "1", value: "0" });
    expect(openingProblem([a, newOpeningRow()])).toBeNull();
    expect(openingProblem([a, { ...a, key: "x" }])).toMatch(/once/);
    expect(openingProblem([{ ...a, qty: "0" }])).toMatch(/Quantity/);
    expect(openingProblem([{ ...a, value: "-1" }])).toMatch(/Value/);
    expect(openingProblem([{ ...a, stock_item_id: "" }])).toMatch(/Choose/);
  });
  it("PUT body drops blank rows; unchanged compares numerically", () => {
    const rows = [
      newOpeningRow({ stock_item_id: "si-monitor", qty: "10", value: "90000" }),
      newOpeningRow(),
    ];
    expect(openingStockInput(rows)).toEqual({
      lines: [{ stock_item_id: "si-monitor", qty: "10", value: "90000" }],
    });
    expect(openingUnchanged(S6_OPENING.opening_stock, rows)).toBe(true);
    expect(openingUnchanged(S6_OPENING.opening_stock, [{ ...rows[0], qty: "11" }])).toBe(false);
    expect(openingUnchanged(S6_OPENING.opening_stock, [])).toBe(false);
  });
});

import { newEntryItemRow, toItemsIntent } from "@/lib/entry";

describe("S5 items intent", () => {
  const row = newEntryItemRow({ stockItemId: "a", qty: "1.5", rate: "10.1234" });
  it("ignores blank rows, omits an empty GST, refuses bad decimals", () => {
    expect(toItemsIntent([row, newEntryItemRow()])).toEqual([
      { stock_item_id: "a", qty: "1.5", rate: "10.1234" },
    ]);
    expect(toItemsIntent([newEntryItemRow()])).toBeNull();
    expect(toItemsIntent([{ ...row, qty: "1.0005" }])).toBeNull();
    expect(toItemsIntent([{ ...row, rate: "0" }])).toBeNull();
    expect(toItemsIntent(Array.from({ length: 101 }, () => ({ ...row })))).toBeNull();
  });
});
