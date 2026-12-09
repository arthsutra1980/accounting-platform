import { act, useState } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import * as api from "@/lib/api";
import type { DayBookQuery } from "@/lib/api";
import { ApiError } from "@/lib/api/errors";
import { FY_OPEN } from "@/test/fixtures/company";
import {
  R1_DAY_BOOK,
  R1_EMPTY,
  R1_NO_CANCELLED,
  R1_REVERSAL,
} from "@/test/fixtures/reports";
import { $, button, click, flush, host, mount, type, unmount } from "@/test/dom";

import * as csv from "./csv";
import { CHANGED_WHILE_EXPORTING } from "./day-book-csv";
import { DayBookView } from "./day-book";
import { readDayBookParams, reportSearch, type DayBookParams } from "./params";

vi.mock("@/lib/api", async (original) => ({
  ...(await original<typeof import("@/lib/api")>()),
  getDayBook: vi.fn(),
  listFinancialYears: vi.fn(),
}));
vi.mock("./csv", async (original) => ({
  ...(await original<typeof import("./csv")>()),
  downloadCsv: vi.fn(),
}));
vi.mock("@/lib/auth/auth-context", () => ({
  useAuth: () => ({
    activeCompany: { id: "c1", name: "Sunrise Enterprise", role: "auditor" },
    activeOrg: null,
  }),
}));

const seen: DayBookParams[] = [];

/** Holds the URL state the way the route does, round-tripping the query. */
function Harness({ url = "" }: { url?: string }) {
  const [search, setSearch] = useState(url);
  return (
    <DayBookView
      params={readDayBookParams(new URLSearchParams(search))}
      onChange={(next) => {
        seen.push(next);
        setSearch(reportSearch(next));
      }}
    />
  );
}

const get = () => vi.mocked(api.getDayBook);
const asked = () => get().mock.calls.at(-1)![0]!;
const cells = () =>
  [...host.querySelectorAll('tr[data-row="voucher"]')].map((r) =>
    [...r.querySelectorAll("td")].map((c) => c.textContent)
  );
const total = () => $('tr[data-row="total"]')!.textContent;
const search = () => $<HTMLInputElement>('[name="search"]')!;
const toggle = () => $<HTMLInputElement>('[name="hide_cancelled"]')!;
const pause = async (ms: number) => {
  await act(() => new Promise((r) => setTimeout(r, ms)));
  await flush();
};

beforeEach(() => {
  seen.length = 0;
  get()
    .mockReset()
    .mockImplementation(async (q?: DayBookQuery) =>
      q?.includeCancelled === false ? R1_NO_CANCELLED : R1_DAY_BOOK
    );
  vi.mocked(api.listFinancialYears).mockReset().mockResolvedValue([FY_OPEN]);
  vi.mocked(csv.downloadCsv).mockReset();
});
afterEach(() => unmount());

describe("Day Book (plan 0014, Fixture A)", () => {
  it("shows the server's 5 rows, pills, links and total", async () => {
    await mount(<Harness />);
    expect(asked()).toEqual({
      fyId: "",
      from: "",
      to: "",
      q: "",
      includeCancelled: true,
      page: 1,
      pageSize: 100,
    });
    expect(cells()).toHaveLength(5);
    expect(cells()[0]).toEqual([
      "1-Apr-2026",
      "OB0001",
      "Opening Balance",
      "—",
      "Opening balances",
      "",
      "₹90,000.00",
    ]);
    expect(cells()[2]).toEqual([
      "10-Nov-2026",
      "S0001",
      "Sales",
      "—",
      "Acme Traders18 × LED Monitor 24in",
      "",
      "₹2,54,880.00",
    ]);
    expect(cells().map((c) => c[5])).toEqual([
      "",
      "",
      "",
      "Cancelled",
      "Cancel contra",
    ]);
    expect(total()).toBe("Total (5 vouchers)₹9,93,880.00");
    expect(
      $<HTMLAnchorElement>('a[href="/books/vouchers/v-s1"]')!.textContent
    ).toBe("S0001");
    expect(search().maxLength).toBe(100);
    expect($('nav[aria-label="Pages"]')).toBeNull();
  });

  it("shows the supplier's invoice no. for a purchase, nothing for a sale on our own number (plan 0018 A7)", async () => {
    await mount(<Harness />);
    const col = host.querySelector('table[aria-label="Day book"] th:nth-child(4)')!;
    expect(col.textContent).toBe("Invoice no.");
    expect(cells().map((c) => c[3])).toEqual(["—", "AT/001", "—", "—", "—"]);
  });

  it("marks a reversal pair and counts several parties", async () => {
    get().mockResolvedValue(R1_REVERSAL);
    await mount(<Harness />);
    expect(cells().map((c) => [c[4], c[5]])).toEqual([
      ["Bharat Components", "Reversed"],
      ["2 parties", "Reversal"],
    ]);
  });

  it("the toggle sends include_cancelled=false and shows the server's answer", async () => {
    await mount(<Harness url="page=3" />);
    await click(toggle());
    expect(asked()).toMatchObject({ includeCancelled: false, page: 1 });
    expect(seen.at(-1)).toMatchObject({ include_cancelled: "false", page: "" });
    expect(cells()).toHaveLength(3);
    expect(total()).toBe("Total (3 vouchers)₹5,69,080.00");
  });

  it("pages through the server's pages", async () => {
    get().mockImplementation(async (q?: DayBookQuery) => ({
      ...R1_DAY_BOOK,
      page: q!.page!,
      count: 105,
    }));
    await mount(<Harness />);
    expect(button("Previous")!.disabled).toBe(true);
    expect($('nav[aria-label="Pages"]')!.textContent).toContain("Page 1 of 2");
    await click(button("Next"));
    expect(asked()).toMatchObject({ page: 2, pageSize: 100 });
    expect(seen.at(-1)!.page).toBe("2");
    expect($('nav[aria-label="Pages"]')!.textContent).toContain(
      "Showing 101–105 of 105 vouchers"
    );
    expect(button("Next")!.disabled).toBe(true);
  });

  it("offers the first page when the URL's page is past the end", async () => {
    get().mockResolvedValue({ ...R1_DAY_BOOK, page: 9, vouchers: [] });
    await mount(<Harness url="page=9" />);
    await click(button("First page"));
    expect(asked().page).toBe(1);
  });

  it("sends q after a 300 ms pause, from page 1, and Clear drops it", async () => {
    await mount(<Harness url="page=2&from=2026-11-01" />);
    const calls = get().mock.calls.length;
    await type(search(), "ac");
    await type(search(), "acme ");
    expect(get().mock.calls.length).toBe(calls);
    await pause(350);
    expect(get().mock.calls.length).toBe(calls + 1);
    expect(asked()).toMatchObject({ q: "acme", page: 1, from: "2026-11-01" });
    expect(search().value).toBe("acme ");

    await click(toggle());
    await click(button("Clear"));
    expect(search().value).toBe("");
    await pause(350);
    expect(seen.at(-1)).toEqual({
      fy: "",
      from: "",
      to: "",
      q: "",
      include_cancelled: "",
      page: "",
    });
  });

  it("reads q from the URL, and says when nothing matches", async () => {
    get().mockResolvedValue(R1_EMPTY);
    await mount(<Harness url="q=%25" />);
    expect(asked().q).toBe("%");
    expect(search().value).toBe("%");
    expect(host.textContent).toContain("No posted vouchers match this filter.");
    expect(readDayBookParams(new URLSearchParams("page=0&q=" + "x".repeat(120))))
      .toMatchObject({ page: "", q: "x".repeat(100) });
  });

  it("shows the server's refusal verbatim", async () => {
    get().mockRejectedValue(
      new ApiError("generic", 422, "from must lie in FY 2026-27")
    );
    await mount(<Harness url="from=2020-01-01" />);
    expect(host.textContent).toContain("from must lie in FY 2026-27");
  });
});

describe("Day Book CSV (D11)", () => {
  const paged = (count: number) => async (q?: DayBookQuery) => {
    const size = q!.pageSize!;
    const start = (q!.page! - 1) * size;
    return {
      ...R1_DAY_BOOK,
      page: q!.page!,
      page_size: size,
      count,
      vouchers: Array.from(
        { length: Math.max(0, Math.min(size, count - start)) },
        (_, i) => ({ ...R1_DAY_BOOK.vouchers[2], id: `v-${start + i}` })
      ),
    };
  };

  it("writes plain server figures and the server total", async () => {
    await mount(<Harness />);
    await click(button("Excel/CSV"));
    expect(asked()).toEqual({
      fyId: "fy-1",
      from: "2026-04-01",
      to: "2027-03-31",
      q: "",
      includeCancelled: true,
      page: 1,
      pageSize: 500,
    });
    const [name, rows] = vi.mocked(csv.downloadCsv).mock.calls[0];
    expect(name).toBe("day-book_Sunrise_Enterprise_2026-04-01_2027-03-31.csv");
    const lines = csv.toCsv(rows).split("\r\n");
    expect(lines).toHaveLength(7);
    expect(lines[3]).toBe(
      '"2026-11-10","S0001","Sales","Acme Traders","18 × LED Monitor 24in","","254880.00"'
    );
    expect(lines[6]).toBe('"","","","","Total (5 vouchers)","","993880.00"');
  });

  it("pages through everything under the current filters", async () => {
    get().mockImplementation(paged(1100));
    await mount(<Harness url="q=acme&include_cancelled=false" />);
    get().mockClear();
    await click(button("Excel/CSV"));
    expect(get().mock.calls.map((c) => [c[0]!.page, c[0]!.pageSize])).toEqual([
      [1, 500],
      [2, 500],
      [3, 500],
    ]);
    expect(asked()).toMatchObject({ q: "acme", includeCancelled: false });
    expect(vi.mocked(csv.downloadCsv).mock.calls[0][1]).toHaveLength(1102);
  });

  it("refuses above 10,000 rows with a message", async () => {
    get().mockImplementation(paged(10_001));
    await mount(<Harness />);
    get().mockClear();
    await click(button("Excel/CSV"));
    expect($('[role="alert"]')!.textContent).toContain(
      "a CSV holds at most 10,000"
    );
    expect(get()).not.toHaveBeenCalled();
    expect(csv.downloadCsv).not.toHaveBeenCalled();
  });

  it("saves nothing if the books change between pages", async () => {
    get().mockImplementation(async (q) => ({
      ...(await paged(600)(q)),
      total: q!.pageSize === 500 && q!.page === 2 ? "1.00" : "993880.00",
    }));
    await mount(<Harness />);
    await click(button("Excel/CSV"));
    expect($('[role="alert"]')!.textContent).toBe(CHANGED_WHILE_EXPORTING);
    expect(csv.downloadCsv).not.toHaveBeenCalled();
  });
});
