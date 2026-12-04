import { useState } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import * as api from "@/lib/api";
import type { ProfitAndLoss } from "@/lib/api";
import { FY_OPEN } from "@/test/fixtures/company";
import { R2_PNL } from "@/test/fixtures/reports";
import { $, button, click, host, mount, type, unmount } from "@/test/dom";

import * as csv from "./csv";
import type { RangeParams } from "./params";
import { ProfitAndLossView } from "./profit-and-loss";
import { UNTRACKED_NOTE, UNTRACKED_WITH_VALUE_NOTE } from "./stock-warnings";

vi.mock("@/lib/api", async (original) => ({
  ...(await original<typeof import("@/lib/api")>()),
  getProfitAndLoss: vi.fn(),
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
  const [params, setParams] = useState<RangeParams>({ fy: "", from: "", to: "" });
  return <ProfitAndLossView params={params} onChange={setParams} />;
}
const get = () => vi.mocked(api.getProfitAndLoss);
const give = (over: Partial<ProfitAndLoss> = {}) =>
  get().mockResolvedValue({ ...R2_PNL, ...over });
const lines = () =>
  [...host.querySelectorAll("tr[data-line]")].map((r) =>
    [...r.querySelectorAll("td")].map((c) => c.textContent)
  );
const line = (key: string) => $(`tr[data-line="${key}"]`)!;

beforeEach(() => {
  get().mockReset();
  give();
  vi.mocked(api.listFinancialYears).mockReset().mockResolvedValue([FY_OPEN]);
  vi.mocked(csv.downloadCsv).mockReset();
});
afterEach(() => unmount());

describe("Profit & Loss (plan 0014, Fixture A)", () => {
  it("lays out the server's figures, hiding empty sections", async () => {
    await mount(<Harness />);
    expect(lines()).toEqual([
      ["Revenue from salesSales ledger credit balance", "₹2,16,000.00"],
      ["Opening stock", "₹90,000.00"],
      ["Add: Purchases", "₹1,90,000.00"],
      ["Less: Closing stockWeighted-average valuation", "₹1,12,000.00"],
      ["Cost of goods sold", "₹1,68,000.00"],
      ["Gross profitGross margin 22.22%", "₹48,000.00"],
      ["Net profitNet margin 22.22%", "₹48,000.00"],
    ]);
    expect($("[data-warning]")).toBeNull();
  });

  it("expands a section to ledgers linking to their statement for the range", async () => {
    await mount(<Harness />);
    expect($("tr[data-ledger]")).toBeNull();
    await click(button("Add: Purchases"));
    const a = $<HTMLAnchorElement>('tr[data-ledger="purchases"] a')!;
    expect(a.textContent).toBe("Purchase GST 18%");
    expect(a.getAttribute("href")).toBe(
      "/masters/ledger?ledger=l-pur18&fy=fy-1&from=2026-04-01&to=2027-03-31"
    );
    await click(button("Add: Purchases"));
    expect($("tr[data-ledger]")).toBeNull();
  });

  it("asks the server for the chosen range", async () => {
    await mount(<Harness />);
    await type("to", "2026-10-31");
    expect(get().mock.calls.at(-1)![0]).toEqual({
      fyId: "",
      from: "",
      to: "2026-10-31",
    });
  });

  it("reads a negative result as a net loss, without margins when null", async () => {
    give({ net_profit: "-5000.00", net_margin_pct: null, gross_margin_pct: null });
    await mount(<Harness />);
    expect(line("net_profit").textContent).toBe("Net loss₹5,000.00");
    expect(line("net_profit").className).toContain("text-danger-fg");
    expect(host.textContent).not.toContain("margin");
  });

  it("warns about items below zero, linking to Stock", async () => {
    give({
      stock_not_counted: [
        { stock_item_id: "i1", name: "Keyboard", close_qty: "-5.000" },
      ],
    });
    await mount(<Harness />);
    const w = $('[data-warning="below-zero"]')!;
    expect(w.textContent).toContain(
      "1 item is below zero and counts as ₹0 in closing stock (Keyboard)."
    );
    expect(w.querySelector("a")!.getAttribute("href")).toBe("/masters/stock");
  });

  it("notes that stock isn't tracked, and never claims ₹0 over a value", async () => {
    give({ stock_tracking: false, closing_stock: "0.00", opening_stock: "0.00" });
    await mount(<Harness />);
    expect($('[data-warning="untracked"]')!.textContent).toBe(`${UNTRACKED_NOTE}.`);
    give({ stock_tracking: false });
    await mount(<Harness />);
    expect($('[data-warning="untracked"]')!.textContent).toBe(
      `${UNTRACKED_WITH_VALUE_NOTE}.`
    );
  });

  it("exports every ledger with the API's plain figures", async () => {
    give({ net_profit: "-5000.00" });
    await mount(<Harness />);
    await click(button("Excel/CSV"));
    const [name, rows] = vi.mocked(csv.downloadCsv).mock.calls[0];
    expect(name).toBe("profit-and-loss_Sunrise_Enterprise_2026-04-01_2027-03-31.csv");
    const text = csv.toCsv(rows).split("\r\n");
    expect(text).toContain('"Add: Purchases","Purchase GST 18%","190000.00"');
    expect(text).toContain('"Net loss","","-5000.00"');
    expect(text).toContain('"Gross margin %","","22.22"');
  });
});
