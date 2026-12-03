import { afterEach, describe, expect, it, vi } from "vitest";

import {
  ApiError,
  getBalanceSheet,
  getDayBook,
  getProfitAndLoss,
} from "@/lib/api";
import { sumPaise } from "@/lib/money";
import {
  R1_DAY_BOOK,
  R1_NO_CANCELLED,
  R2_PNL,
  R3_BALANCE_SHEET,
  R3_MOVED,
  R3_OVERDRAFT,
} from "@/test/fixtures/reports";

function mockFetch(status: number, body: unknown) {
  const fetch = vi.fn().mockImplementation(
    async () =>
      new Response(JSON.stringify(body), {
        status,
        headers: { "Content-Type": "application/json" },
      })
  );
  vi.stubGlobal("fetch", fetch);
  return fetch;
}
const path = (fetch: ReturnType<typeof mockFetch>, i = 0) =>
  String(fetch.mock.calls[i][0]).replace(/^https?:\/\/[^/]+/, "");

afterEach(() => vi.unstubAllGlobals());

describe("Reports API (plan 0014 contract v1)", () => {
  it("R1 unwraps `day_book`; only set params are sent", async () => {
    const fetch = mockFetch(200, { day_book: R1_DAY_BOOK });
    expect(await getDayBook()).toEqual(R1_DAY_BOOK);
    expect(path(fetch)).toBe("/api/v1/reports/day-book");

    await getDayBook({
      fyId: "fy-1",
      from: "2026-04-01",
      to: "2027-03-31",
      q: "a&b %",
      includeCancelled: false,
      page: 2,
      pageSize: 100,
    });
    expect(path(fetch, 1)).toBe(
      "/api/v1/reports/day-book?fy_id=fy-1&from=2026-04-01&to=2027-03-31" +
        "&q=a%26b+%25&include_cancelled=false&page=2&page_size=100"
    );
    await getDayBook({ includeCancelled: true, q: "" });
    expect(path(fetch, 2)).toBe("/api/v1/reports/day-book");
  });

  it("R2 and R3 unwrap their envelopes", async () => {
    let fetch = mockFetch(200, { profit_and_loss: R2_PNL });
    expect(await getProfitAndLoss({ fyId: "fy-1", to: "2026-10-31" })).toEqual(
      R2_PNL
    );
    expect(path(fetch)).toBe(
      "/api/v1/reports/profit-and-loss?fy_id=fy-1&to=2026-10-31"
    );
    fetch = mockFetch(200, { balance_sheet: R3_BALANCE_SHEET });
    expect(await getBalanceSheet({ asOf: "2027-03-31" })).toEqual(
      R3_BALANCE_SHEET
    );
    expect(path(fetch)).toBe("/api/v1/reports/balance-sheet?as_of=2027-03-31");
  });

  it("a refusal keeps the server's detail and isn't logged", async () => {
    const log = vi.spyOn(console, "error").mockImplementation(() => {});
    mockFetch(422, { detail: "from must not be after to" });
    const err = await getDayBook().catch((e) => e);
    expect(err).toBeInstanceOf(ApiError);
    expect(err.detail).toBe("from must not be after to");
    expect(log).not.toHaveBeenCalled();
    log.mockRestore();
  });
});

// guards the hand-typed fixtures against a slip (tests only: screens never add)
describe("Reports fixtures", () => {
  const same = (values: string[], total: string) =>
    expect(sumPaise(values)).toBe(sumPaise([total]));

  it("Day Book rows add up to the server total", () => {
    for (const b of [R1_DAY_BOOK, R1_NO_CANCELLED]) {
      expect(b.vouchers).toHaveLength(b.count);
      same(
        b.vouchers.map((v) => v.amount),
        b.total
      );
    }
    expect(R1_DAY_BOOK.total).toBe("993880.00");
    expect(R1_NO_CANCELLED.total).toBe("569080.00");
  });

  it("every balance sheet variant balances", () => {
    for (const s of [R3_BALANCE_SHEET, R3_OVERDRAFT, R3_MOVED]) {
      for (const side of [s.assets, s.liabilities, s.equity]) {
        same(
          side.groups.map((g) => g.amount),
          side.total
        );
        for (const g of side.groups)
          same(
            [...g.ledgers, ...g.children].map((x) => x.amount),
            g.amount
          );
      }
      same(
        [s.liabilities.total, s.equity.total, s.current_profit],
        s.equity_and_liabilities_total
      );
      expect(s.equity_and_liabilities_total).toBe(s.assets.total);
    }
  });
});
