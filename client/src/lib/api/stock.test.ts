import { afterEach, describe, expect, it, vi } from "vitest";

import {
  ApiError,
  closeFinancialYear,
  createStockItem,
  deleteStockItem,
  getOpeningStock,
  getStockItems,
  getStockMovements,
  getVoucher,
  previewEntry,
  setOpeningStock,
  updateStockItem,
} from "@/lib/api";
import {
  S1_EMPTY,
  S1_KEYBOARD,
  S1_STOCK,
  S1_WITH_NEGATIVE,
  S5_PREVIEW,
  S6_EMPTY,
  S6_OPENING,
  S7_EMPTY,
  S7_MOVEMENTS,
  S8_CLOSE,
  S8_PURCHASE,
} from "@/test/fixtures/stock";

const json = (status: number, body: unknown) =>
  new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });

function mockFetch(status: number, body?: unknown) {
  const fetch = vi
    .fn()
    .mockImplementation(async () =>
      body === undefined ? new Response(null, { status }) : json(status, body)
    );
  vi.stubGlobal("fetch", fetch);
  return fetch;
}

afterEach(() => vi.unstubAllGlobals());

describe("Stock API (plan 0012 contract v1)", () => {
  it("S1 unwraps `stock`; fy_id/as_of only when given", async () => {
    const fetch = mockFetch(200, S1_STOCK);
    const stock = await getStockItems();
    expect(stock).toEqual(S1_STOCK.stock);
    expect(stock.negative_count).toBe(0);
    expect(stock.items[0].avg_cost).toBe("9333.3333");
    expect(fetch.mock.calls[0][0]).toMatch(/\/api\/v1\/stock-items$/);
    await getStockItems({ fyId: "fy-1", asOf: "2026-04-30" });
    expect(fetch.mock.calls[1][0]).toMatch(
      /stock-items\?fy_id=fy-1&as_of=2026-04-30$/
    );
  });

  it("S1 keeps empty arrays, null averages and the negative count", async () => {
    mockFetch(200, S1_EMPTY);
    const empty = await getStockItems();
    expect(empty.items).toEqual([]);
    expect(empty.totals.close_value).toBe("0.00");
    mockFetch(200, S1_WITH_NEGATIVE);
    const neg = await getStockItems();
    expect(neg.negative_count).toBe(1);
    expect(neg.items.map((i) => i.status)).toEqual(["negative", "ok", "low"]);
    expect(neg.items[2].avg_cost).toBeNull();
    expect(neg.items[2].hsn_sac).toBeNull();
  });

  it("S2/S3/S4 hit /stock-items with the right verbs and bodies", async () => {
    const fetch = mockFetch(201, { item: S1_KEYBOARD });
    const item = await createStockItem({ name: "Wireless Keyboard", gst_rate: "0.25", unit: "PCS" });
    expect(item).toEqual(S1_KEYBOARD);
    let [url, init] = fetch.mock.calls[0];
    expect(url).toMatch(/\/api\/v1\/stock-items$/);
    expect(init.method).toBe("POST");
    expect(JSON.parse(init.body)).toEqual({ name: "Wireless Keyboard", gst_rate: "0.25", unit: "PCS" });

    await updateStockItem("si-kbd", { hsn_sac: null });
    [url, init] = fetch.mock.calls[1];
    expect(url).toMatch(/\/api\/v1\/stock-items\/si-kbd$/);
    expect(init.method).toBe("PATCH");
    expect(JSON.parse(init.body)).toEqual({ hsn_sac: null });

    const del = mockFetch(204);
    await expect(deleteStockItem("si-kbd")).resolves.toBeUndefined();
    expect(del.mock.calls[0][1].method).toBe("DELETE");
  });

  it("S2 clash keeps the server's text", async () => {
    mockFetch(409, { detail: 'A stock item named "LED Monitor 24in" already exists' });
    const err = await createStockItem({ name: "led monitor 24in", gst_rate: "18" }).catch((e) => e);
    expect(err).toBeInstanceOf(ApiError);
    expect(err.status).toBe(409);
    expect(err.detail).toBe('A stock item named "LED Monitor 24in" already exists');
  });

  it("S6 GET/PUT unwrap `opening_stock`; PUT sends the full set", async () => {
    const fetch = mockFetch(200, S6_OPENING);
    expect(await getOpeningStock()).toEqual(S6_OPENING.opening_stock);
    expect(fetch.mock.calls[0][0]).toMatch(/\/api\/v1\/stock\/opening$/);
    mockFetch(200, { opening_stock: S6_EMPTY });
    const put = vi.mocked(globalThis.fetch);
    const res = await setOpeningStock({ lines: [] });
    expect(res.lines).toEqual([]);
    const [, init] = put.mock.calls[0];
    expect(init!.method).toBe("PUT");
    expect(JSON.parse(init!.body as string)).toEqual({ lines: [] });
  });

  it("S7 unwraps `movements`, sends only the filters it has", async () => {
    const fetch = mockFetch(200, S7_MOVEMENTS);
    const m = await getStockMovements("si-monitor");
    expect(m).toEqual(S7_MOVEMENTS.movements);
    expect(m.rows[3].is_contra).toBe(true);
    expect(fetch.mock.calls[0][0]).toMatch(/\/stock-items\/si-monitor\/movements$/);
    await getStockMovements("si-monitor", { fyId: "fy-1", from: "2026-04-01", to: null });
    expect(fetch.mock.calls[1][0]).toMatch(/movements\?fy_id=fy-1&from=2026-04-01$/);
    mockFetch(200, { movements: S7_EMPTY });
    expect((await getStockMovements("si-monitor")).rows).toEqual([]);
  });

  it("S5 preview keeps `items` and `stock_checks`", async () => {
    mockFetch(200, { preview: S5_PREVIEW });
    const p = await previewEntry({
      type: "sales",
      fy_id: "fy-1",
      date: "2026-04-30",
      party_ledger_id: "l-acme",
      place_of_supply: "intra",
      items: [
        { stock_item_id: "si-a", qty: "2", rate: "500.00", gst_rate: "18" },
        { stock_item_id: "si-b", qty: "3", rate: "333.33", gst_rate: "5" },
      ],
    });
    expect(p.items).toHaveLength(2);
    expect(p.stock_checks?.[1].status).toBe("warn");
  });

  it("S8 voucher `items` and the close `stock` block", async () => {
    mockFetch(200, { voucher: S8_PURCHASE });
    expect((await getVoucher("v-p1")).items).toEqual(S8_PURCHASE.items);
    mockFetch(200, S8_CLOSE);
    const res = await closeFinancialYear("fy-1", "fy-2");
    expect(res.stock?.carried_value).toBe("112000.00");
    expect(res.stock?.not_carried).toHaveLength(1);
    mockFetch(200, { opening_voucher: null });
    expect((await closeFinancialYear("fy-1", "fy-2")).stock).toBeUndefined();
  });
});
