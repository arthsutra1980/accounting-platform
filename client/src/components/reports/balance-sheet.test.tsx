import { useState } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import * as api from "@/lib/api";
import type { BalanceSheet } from "@/lib/api";
import { FY_OPEN } from "@/test/fixtures/company";
import {
  R3_BALANCE_SHEET,
  R3_MOVED,
  R3_OVERDRAFT,
} from "@/test/fixtures/reports";
import { $, button, click, host, mount, type, unmount } from "@/test/dom";

import { BalanceSheetView } from "./balance-sheet";
import * as csv from "./csv";
import type { AsOfParams } from "./params";

vi.mock("@/lib/api", async (original) => ({
  ...(await original<typeof import("@/lib/api")>()),
  getBalanceSheet: vi.fn(),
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

function Harness() {
  const [params, setParams] = useState<AsOfParams>({ fy: "", as_of: "" });
  return <BalanceSheetView params={params} onChange={setParams} />;
}
const get = () => vi.mocked(api.getBalanceSheet);
const give = (data: BalanceSheet) => get().mockResolvedValue(data);
const column = (title: string) => $(`table[aria-label="${title}"]`)!;
const left = () => column("Equity & liabilities");
const right = () => column("Assets");
const rows = (table: HTMLElement) =>
  [...table.querySelectorAll("tbody tr:not([aria-hidden])")].map((r) =>
    [...r.querySelectorAll("td")].map((c) => c.textContent)
  );
const open = (label: string, within: HTMLElement) =>
  click(button(label, within));

beforeEach(() => {
  get().mockReset();
  give(R3_BALANCE_SHEET);
  vi.mocked(api.listFinancialYears).mockReset().mockResolvedValue([FY_OPEN]);
  vi.mocked(csv.downloadCsv).mockReset();
});
afterEach(() => unmount());

describe("Balance Sheet (plan 0014, Fixture A)", () => {
  it("shows both columns with the server's totals and the moved input GST", async () => {
    await mount(<Harness />);
    expect(rows(left())).toEqual([
      ["Capital Account", "₹90,000.00"],
      ["Add: Profit for the period", "₹48,000.00"],
      ["Current Liabilities", "₹2,63,080.00"],
      ["Total", "₹4,01,080.00"],
    ]);
    expect(rows(right())).toEqual([
      ["Current Assets", "₹3,66,880.00"],
      ["Duties & Taxes (debit balances)", "₹34,200.00"],
      ["Total", "₹4,01,080.00"],
    ]);
    await open("Duties & Taxes (debit balances)", right());
    expect(rows(right())).toEqual(
      expect.arrayContaining([
        ["Input CGST", "₹17,100.00"],
        ["Input SGST", "₹17,100.00"],
      ])
    );
  });

  it("collapses parties into one line with the server's party total", async () => {
    await mount(<Harness />);
    await open("Current Assets", right());
    expect(rows(right())).toContainEqual(["Customers (1)", "₹2,54,880.00"]);
    expect(right().textContent).not.toContain("Acme Traders");
    await open("Customers (1)", right());
    expect(
      $<HTMLAnchorElement>('tr[data-ledger="Acme Traders"] a')!.getAttribute("href")
    ).toBe("/masters/ledger?ledger=l-acme&fy=fy-1&from=2026-04-01&to=2027-03-31");

    await open("Current Liabilities", left());
    expect(rows(left())).toContainEqual(["Suppliers (1)", "₹2,24,200.00"]);
    expect(rows(left())).toContainEqual(["Duties & Taxes", "₹38,880.00"]);
  });

  it("names the closing stock line and links it to Stock", async () => {
    await mount(<Harness />);
    await open("Current Assets", right());
    await open("Stock-in-Hand", right());
    const a = $<HTMLAnchorElement>('tr[data-ledger="Stock-in-Hand"] a')!;
    expect(a.textContent).toBe("Closing stock (from stock items)");
    expect(a.getAttribute("href")).toBe("/masters/stock");
  });

  it("asks the server for the chosen date", async () => {
    await mount(<Harness />);
    await type("as_of", "2026-10-31");
    expect(get().mock.calls.at(-1)![0]).toEqual({ fyId: "", asOf: "2026-10-31" });
  });
});

describe("Balance Sheet status (D9)", () => {
  const status = () => $("[data-status]")!;

  it("amber when the opening balances differ", async () => {
    await mount(<Harness />);
    expect(status().getAttribute("data-status")).toBe("opening");
    expect(status().textContent).toBe(
      "Balanced — opening balances differ by ₹90,000.00: enter the matching capital or liabilities in Settings → Opening balances"
    );
    expect($('a[href="/settings?tab=opening-balances"]')).not.toBeNull();
  });

  it("green when balanced with no opening difference", async () => {
    give({ ...R3_BALANCE_SHEET, opening_difference: "0.00" });
    await mount(<Harness />);
    expect(status().getAttribute("data-status")).toBe("balanced");
    expect(status().textContent).toBe("Balanced");
  });

  it("red when the server says it doesn't balance", async () => {
    give({ ...R3_BALANCE_SHEET, balanced: false, difference: "-12.50" });
    await mount(<Harness />);
    expect(status().getAttribute("data-status")).toBe("unbalanced");
    expect(status().textContent).toBe("Not balanced — difference -₹12.50");
  });
});

describe("Balance Sheet variants", () => {
  it("shows an overdraft as a moved Bank Accounts node under liabilities", async () => {
    give(R3_OVERDRAFT);
    await mount(<Harness />);
    expect(rows(left())).toContainEqual([
      "Bank Accounts (credit balances)",
      "₹10,000.00",
    ]);
    expect(rows(left()).at(-1)).toEqual(["Total", "₹4,01,080.00"]);
  });

  it("keeps a customer's advance a customer under liabilities", async () => {
    give(R3_MOVED);
    await mount(<Harness />);
    await open("Current Assets (credit balances)", left());
    expect(rows(left())).toContainEqual(["Customers (1)", "₹25,000.00"]);
  });

  it("reads a loss as Less, and shows both stock warnings", async () => {
    give({
      ...R3_BALANCE_SHEET,
      current_profit: "-5000.00",
      stock_tracking: false,
      stock_not_counted: [
        { stock_item_id: "i1", name: "Keyboard", close_qty: "-5.000" },
        { stock_item_id: "i2", name: "Mouse", close_qty: "-1.000" },
      ],
    });
    await mount(<Harness />);
    expect(rows(left())).toContainEqual(["Less: Loss for the period", "₹5,000.00"]);
    expect($('[data-warning="below-zero"]')!.textContent).toContain(
      "2 items are below zero and count as ₹0"
    );
    expect($('[data-warning="untracked"]')).not.toBeNull();
  });

  it("exports every group and ledger with the API's plain figures", async () => {
    await mount(<Harness />);
    await click(button("Excel/CSV", host));
    const [name, data] = vi.mocked(csv.downloadCsv).mock.calls[0];
    expect(name).toBe("balance-sheet_Sunrise_Enterprise_2027-03-31.csv");
    const text = csv.toCsv(data).split("\r\n");
    expect(text).toEqual(
      expect.arrayContaining([
        '"Equity & liabilities","Add: Profit for the period","","48000.00"',
        '"Equity & liabilities","Current Liabilities / Duties & Taxes","Output CGST","19440.00"',
        '"Equity & liabilities","Total","","401080.00"',
        '"Assets","Current Assets / Stock-in-Hand","Closing stock (from stock items)","112000.00"',
        '"Assets","Current Assets","Acme Traders","254880.00"',
        '"Assets","Duties & Taxes (debit balances)","Input CGST","17100.00"',
        '"Assets","Total","","401080.00"',
      ])
    );
  });
});
