import { afterEach, describe, expect, it, vi } from "vitest";

import {
  ApiError,
  createItemFromLine,
  deleteStockMapping,
  getStockMappings,
  putStockMapping,
} from "@/lib/api";
import type { LineStockStatus, LineStockVia } from "@/lib/api/types";
import { documentInvoice } from "@/test/fixtures/inbox";
import {
  lineStockOf,
  NEEDS_ITEM,
  stockInvoice,
  T1_STOCK,
  T5_PARTY_NOT_STOCK,
  T5_ROW,
} from "@/test/fixtures/stock-inbox";
import {
  attentionText,
  changedBy,
  chipView,
  formatChangedOn,
  guessGstRate,
  guessUnit,
  itemFromLineInput,
  lineActions,
  lineItemForm,
  lineItemProblem,
  lineStock,
  mappingInput,
  mappingRefusal,
  mappingScope,
  mappingTarget,
  parseLineStock,
} from "@/lib/stock-inbox";

const json = (status: number, body: unknown) =>
  new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
function mockFetch(status: number, body?: unknown) {
  const f = vi
    .fn()
    .mockImplementation(async () =>
      body === undefined ? new Response(null, { status }) : json(status, body)
    );
  vi.stubGlobal("fetch", f);
  return f;
}
afterEach(() => vi.unstubAllGlobals());

describe("T1 parser", () => {
  const statuses: LineStockStatus[] = [
    "matched", "needs_item", "needs_unit", "needs_qty", "not_stock",
  ];
  const vias: LineStockVia[] = ["mapping_party", "mapping", "name", "sac", "disabled"];

  it.each(statuses)("accepts status %s", (status) => {
    expect(parseLineStock({ ...T1_STOCK, status })?.status).toBe(status);
  });
  it.each(vias)("accepts via %s", (via) => {
    expect(parseLineStock({ ...T1_STOCK, via })?.via).toBe(via);
  });
  it("keeps the contract example whole", () => {
    expect(parseLineStock(T1_STOCK)).toEqual(T1_STOCK);
  });
  it("reads null fields (needs_item) as null", () => {
    const s = parseLineStock(NEEDS_ITEM)!;
    expect(s.via).toBeNull();
    expect(s.stock_item_id).toBeNull();
    expect(s.stock_item_name).toBeNull();
    expect(s.mapping_id).toBeNull();
    expect(s.mapping_party_id).toBeNull();
    expect(s.can_add_mapping).toBe(true);
    expect(s.message).toBe("No item matches this line yet");
  });
  it("shows nothing for absent, malformed or unknown-status stock", () => {
    expect(parseLineStock(undefined)).toBeNull();
    expect(parseLineStock(null)).toBeNull();
    expect(parseLineStock("matched")).toBeNull();
    expect(parseLineStock({ ...T1_STOCK, status: "weird" })).toBeNull();
  });
  it("an unknown via becomes null; flags are true only when exactly true", () => {
    const s = parseLineStock({ ...T1_STOCK, via: "magic", can_change_mapping: "yes" })!;
    expect(s.via).toBeNull();
    expect(s.can_change_mapping).toBe(false);
  });
  it("`disabled` (stock off) hides the chip", () => {
    const line = stockInvoice(lineStockOf({ status: "not_stock", via: "disabled" })).items[0];
    expect(lineStock(line)).toBeNull();
    expect(lineStock(documentInvoice().items[0])).toBeNull();
  });
});

describe("chip + header wording", () => {
  it("labels every status and via", () => {
    expect(chipView(lineStockOf({ via: "mapping_party" }))).toEqual({
      label: "Matched", tone: "good", via: "party mapping",
    });
    expect(chipView(lineStockOf({ via: "mapping" })).via).toBe("mapping");
    expect(chipView(lineStockOf({ via: "name" })).via).toBe("name");
    expect(chipView(lineStockOf({ status: "not_stock", via: "sac" }))).toEqual({
      label: "Not stock", tone: "neutral", via: "SAC",
    });
    expect(chipView(NEEDS_ITEM)).toEqual({ label: "Needs item", tone: "warn", via: null });
    expect(chipView(lineStockOf({ status: "needs_unit" })).label).toBe("Needs unit");
    expect(chipView(lineStockOf({ status: "needs_qty" })).label).toBe("Needs qty");
  });
  it("counts lines needing attention from the server statuses", () => {
    const inv = stockInvoice(NEEDS_ITEM);
    expect(attentionText(inv)).toBe("1 line needs attention");
    const two = { ...inv, items: [inv.items[0], { ...inv.items[0], stock: lineStockOf({ status: "needs_qty" }) }, { ...inv.items[0], stock: T1_STOCK }] };
    expect(attentionText(two)).toBe("2 lines need attention");
    expect(attentionText(stockInvoice(T1_STOCK))).toBeNull();
  });
});

describe("actions gating (flags from the server)", () => {
  it("needs_item + can_add_mapping → choose, create, not stock; no forget", () => {
    expect(lineActions(NEEDS_ITEM)).toEqual({
      choose: true, create: true, notStock: true, forget: false, changing: false,
    });
  });
  it("matched + can_change_mapping → change and forget; no create", () => {
    expect(lineActions(T1_STOCK)).toEqual({
      choose: true, create: false, notStock: true, forget: true, changing: true,
    });
  });
  it("no flags → nothing", () => {
    const a = lineActions(lineStockOf({ can_add_mapping: false, can_change_mapping: false }));
    expect(a.choose || a.create || a.notStock || a.forget).toBe(false);
  });
  it("name-matched line has no mapping to forget", () => {
    expect(lineActions(lineStockOf({ via: "name", mapping_id: null })).forget).toBe(false);
  });
});

describe("request bodies", () => {
  it("T3 scopes to the party only when asked and known", () => {
    const base = { description: "MS ANGLE", stockItemId: "si-1", documentId: "d1" };
    expect(mappingInput({ ...base, scoped: false, partyId: "p1" })).toEqual({
      description: "MS ANGLE", stock_item_id: "si-1", party_id: null, document_id: "d1",
    });
    expect(mappingInput({ ...base, scoped: true, partyId: "p1" }).party_id).toBe("p1");
    expect(mappingInput({ ...base, scoped: true, partyId: null }).party_id).toBeNull();
    expect(mappingInput({ ...base, stockItemId: null, scoped: false, partyId: null }).stock_item_id).toBeNull();
  });
  it("T6 prefills from the line and sends the key as shown", () => {
    const line = { ...documentInvoice().items[0], description: "  MS  Angle 40x40 ", unit: "Kgs", hsn_sac: "7216", gst_rate: 18 };
    const form = lineItemForm(line);
    expect(form).toEqual({ name: "MS Angle 40x40", unit: "KGS", hsn_sac: "7216", gst_rate: "18" });
    expect(itemFromLineInput(NEEDS_ITEM, form, true)).toEqual({
      description_key: "ms angle 40x40", party_scoped: true,
      name: "MS Angle 40x40", unit: "KGS", gst_rate: "18", hsn_sac: "7216",
    });
    expect("hsn_sac" in itemFromLineInput(NEEDS_ITEM, { ...form, hsn_sac: "" }, false)).toBe(false);
  });
  it("prefill guesses: unknown unit → NOS, off-list rate → none, bad HSN → none", () => {
    expect(guessUnit("bundle")).toBe("NOS");
    expect(guessUnit("PCS")).toBe("PCS");
    expect(guessUnit(null)).toBe("NOS");
    expect(guessGstRate(0.25)).toBe("0.25");
    expect(guessGstRate(7)).toBe("");
    expect(guessGstRate(null)).toBe("");
    expect(lineItemForm({ ...documentInvoice().items[0], hsn_sac: "72" }).hsn_sac).toBe("");
  });
  it("T6 form problems", () => {
    const ok = { name: "A", unit: "NOS", hsn_sac: "", gst_rate: "18" };
    expect(lineItemProblem(ok)).toBeNull();
    expect(lineItemProblem({ ...ok, name: " " })).toBe("Give the item a name.");
    expect(lineItemProblem({ ...ok, gst_rate: "" })).toBe("Choose a GST rate for this item");
    expect(lineItemProblem({ ...ok, name: "x".repeat(121) })).toBe("Give the item a shorter name");
    expect(lineItemProblem({ ...ok, hsn_sac: "12" })).toBe("HSN/SAC is 4, 6 or 8 digits.");
  });
});

describe("refusals + mapping rows", () => {
  it("shows the server's own text for 403/404/409/422", () => {
    const e = (s: number, d: unknown) => new ApiError("x", s, d);
    expect(mappingRefusal(e(403, "Only an accountant can change an existing mapping"))).toBe(
      "Only an accountant can change an existing mapping"
    );
    expect(mappingRefusal(e(409, "The reading changed — refresh and try again"))).toBe(
      "The reading changed — refresh and try again"
    );
    expect(mappingRefusal(e(422, "Description is empty"))).toBe("Description is empty");
    expect(mappingRefusal(e(422, [{ loc: [] }]))).toMatch(/couldn't be saved/);
    expect(mappingRefusal(e(500, "boom"))).toBeNull();
    expect(mappingRefusal(new Error("net"))).toBeNull();
  });
  it("words scope, target and last change", () => {
    expect(mappingScope(T5_ROW)).toBe("All parties");
    expect(mappingTarget(T5_ROW)).toBe("MS Angle 40x40");
    expect(mappingScope(T5_PARTY_NOT_STOCK)).toBe("Bharat Steel");
    expect(mappingTarget(T5_PARTY_NOT_STOCK)).toBe("Not stock");
    expect(formatChangedOn("2026-12-02T10:00:00Z")).toBe("2 Dec 2026");
    expect(formatChangedOn("nope")).toBe("");
    expect(changedBy(T5_ROW)).toBe("Ravi · 2 Dec 2026");
  });
});

describe("T3–T6 calls", () => {
  it("T3 PUT sends the four keys and returns mapping + replaced", async () => {
    const f = mockFetch(200, { mapping: T5_ROW, replaced: null });
    const body = { description: "MS ANGLE", stock_item_id: null, party_id: null, document_id: "d1" };
    const r = await putStockMapping(body);
    expect(r.mapping).toEqual(T5_ROW);
    expect(r.replaced).toBeNull();
    const [url, init] = f.mock.calls[0];
    expect(url).toMatch(/\/api\/v1\/stock-mappings$/);
    expect(init.method).toBe("PUT");
    expect(JSON.parse(init.body)).toEqual(body);
  });
  it("T3 403 is an ApiError with the server text", async () => {
    mockFetch(403, { detail: "Only an accountant can change an existing mapping" });
    const err = await putStockMapping({ description: "x", stock_item_id: null, party_id: null, document_id: null }).catch((e) => e);
    expect(err).toBeInstanceOf(ApiError);
    expect(err.status).toBe(403);
    expect(err.detail).toBe("Only an accountant can change an existing mapping");
  });
  it("T4 DELETE → 204", async () => {
    const f = mockFetch(204);
    await expect(deleteStockMapping("map-1")).resolves.toBeUndefined();
    expect(f.mock.calls[0][0]).toMatch(/\/stock-mappings\/map-1$/);
    expect(f.mock.calls[0][1].method).toBe("DELETE");
  });
  it("T5 GET unwraps `mappings`; filters only when given", async () => {
    const f = mockFetch(200, { mappings: [T5_ROW] });
    expect(await getStockMappings()).toEqual([T5_ROW]);
    expect(f.mock.calls[0][0]).toMatch(/\/stock-mappings$/);
    await getStockMappings({ stockItemId: "si-1", notStock: true, partyId: "p1" });
    expect(f.mock.calls[1][0]).toMatch(
      /stock-mappings\?stock_item_id=si-1&not_stock=true&party_id=p1$/
    );
  });
  it("T6 POST hits the line's path and returns item + mapping", async () => {
    const f = mockFetch(201, { item: { id: "si-new" }, mapping: T5_ROW });
    const r = await createItemFromLine("d1", 1, 2, { description_key: "k", party_scoped: false });
    expect(r.mapping).toEqual(T5_ROW);
    expect(f.mock.calls[0][0]).toMatch(/\/documents\/d1\/invoices\/1\/items\/2\/stock-item$/);
    expect(f.mock.calls[0][1].method).toBe("POST");
  });
});
