import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import * as api from "@/lib/api";
import type { Ledger, OpeningBalances } from "@/lib/api/types";
import {
  FY_NEXT,
  FY_OPEN,
  K1_COMPANY,
  K6_PERIODS,
  K7_OPENING,
  OPENING_LEDGERS,
} from "@/test/fixtures/company";
import { S8_CLOSE } from "@/test/fixtures/stock";
import {
  $,
  button,
  click,
  field,
  host,
  mount,
  submit,
  type,
  unmount,
} from "@/test/dom";

import { SettingsView } from "./settings-view";

vi.mock("@/lib/api", async (original) => ({
  ...(await original<typeof import("@/lib/api")>()),
  getCompany: vi.fn(),
  listFinancialYears: vi.fn(),
  listPeriods: vi.fn(),
  closeFinancialYear: vi.fn(),
  getOpeningBalances: vi.fn(),
  setOpeningBalances: vi.fn(),
  listLedgers: vi.fn(),
  updateCompany: vi.fn(),
}));
vi.mock("@/lib/api/retention", async (original) => ({
  ...(await original<typeof import("@/lib/api/retention")>()),
  getCompanyRetention: vi.fn().mockResolvedValue({
    years: 8,
    inherited: true,
    org_default_years: 8,
    choices: [8, 10, 12],
    short_retention_days: 30,
    grace_days: 7,
    can_edit: false,
  }),
}));
vi.mock("@/lib/auth/auth-context", () => ({
  useAuth: () => ({
    activeCompany: { id: "c1", name: "Sunrise", role: "org_admin" },
    activeOrg: { id: "o1", role: "org_admin" },
    isAdmin: true,
  }),
}));
vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn() }) }));
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

const STOCK_LEDGER: Ledger = {
  id: "l-stock",
  account_group_id: "g-stock",
  party_id: null,
  name: "Stock-in-Hand",
  code: "STOCK_IN_HAND",
  is_system: true,
  group_name: "Stock-in-Hand",
  nature: "asset",
  kind: "stock",
};

/** K7 with the S8 Stock-in-Hand line (source stock_items). */
const WITH_STOCK: OpeningBalances = {
  ...K7_OPENING.opening,
  lines: [
    { ...K7_OPENING.opening.lines[0], source: "manual" },
    {
      ledger_id: "l-stock",
      ledger_name: "Stock-in-Hand",
      kind: "stock",
      nature: "asset",
      debit: "90000.00",
      credit: "0.00",
      source: "stock_items",
    },
  ],
};

beforeEach(() => {
  vi.mocked(api.getCompany).mockReset().mockResolvedValue(K1_COMPANY);
  vi.mocked(api.listFinancialYears)
    .mockReset()
    .mockResolvedValue([FY_OPEN, FY_NEXT]);
  vi.mocked(api.listPeriods).mockReset().mockResolvedValue(K6_PERIODS);
  vi.mocked(api.listLedgers)
    .mockReset()
    .mockResolvedValue([...OPENING_LEDGERS, STOCK_LEDGER]);
  vi.mocked(api.getOpeningBalances).mockReset().mockResolvedValue(WITH_STOCK);
  vi.mocked(api.setOpeningBalances).mockReset().mockResolvedValue(WITH_STOCK);
  vi.mocked(api.closeFinancialYear).mockReset();
});
afterEach(() => unmount());

describe("Settings with stock (FE6)", () => {
  it("Opening balances: Stock-in-Hand is read-only 'From stock items' and never sent in K8", async () => {
    await mount(<SettingsView tab="opening-balances" onTab={vi.fn()} />);
    const row = $("tbody[data-group=stock] tr[data-stock-line]")!;
    expect(row.textContent).toContain("Stock-in-Hand");
    expect(row.textContent).toContain("From stock items");
    expect(row.textContent).toContain("₹90,000.00");
    expect(row.querySelector("input")).toBeNull();
    expect(row.querySelector("a")!.getAttribute("href")).toBe("/masters/stock");
    expect(host.querySelector('[name="debit-l-stock"]')).toBeNull();

    await type("credit-l-capital", "75000");
    await submit(host.querySelector("form"));
    const sent = vi.mocked(api.setOpeningBalances).mock.lastCall![1];
    expect(sent.lines.map((l) => l.ledger_id)).toEqual(["l-cash", "l-capital"]);
    expect(field<HTMLInputElement>("debit-l-cash").value).toBe("50000.00");
  });

  it("Close year shows the S8 carried stock before closing the dialog", async () => {
    vi.mocked(api.closeFinancialYear).mockResolvedValue(S8_CLOSE);
    await mount(<SettingsView tab="financial-years" onTab={vi.fn()} />);
    await click(button("Close year"));
    await submit(host.querySelector('[role="dialog"] form'));
    const result = $('[role="dialog"]')!;
    expect(button("Cancel", result)).toBeUndefined();
    const box = $("[data-carried-stock]")!.textContent!;
    expect(box).toContain("Stock-in-Hand opening: ₹1,12,000.00");
    expect(box).toContain("Retained Earnings credited with ₹22,000.00");
    expect(box).toContain(
      "Not carried (below zero at year end): Gel Pen Box (-3).",
    );
    await submit(host.querySelector('[role="dialog"] form'));
    expect($('[role="dialog"]')).toBeNull();
  });

  it("Close year without a stock block closes straight away", async () => {
    vi.mocked(api.closeFinancialYear).mockResolvedValue({
      opening_voucher: null,
    });
    await mount(<SettingsView tab="financial-years" onTab={vi.fn()} />);
    await click(button("Close year"));
    await submit(host.querySelector('[role="dialog"] form'));
    expect($('[role="dialog"]')).toBeNull();
  });
});

describe("Company → Stock items switch (plan 0013)", () => {
  it("turns stock off only after confirming, sending just stock_enabled", async () => {
    vi.mocked(api.updateCompany).mockResolvedValue({
      ...K1_COMPANY.company,
      stock_enabled: false,
    });
    await mount(<SettingsView tab="company" onTab={vi.fn()} />);
    expect(host.textContent).toContain("Stock items");
    await click(button("Turn off"));
    expect(api.updateCompany).not.toHaveBeenCalled();
    await click(button("Keep on"));
    await click(button("Turn off"));
    await click(button("Turn stock off"));
    expect(vi.mocked(api.updateCompany).mock.lastCall![0]).toEqual({
      stock_enabled: false,
    });
  });

  it("turns stock on straight away", async () => {
    vi.mocked(api.getCompany).mockResolvedValue({
      ...K1_COMPANY,
      company: { ...K1_COMPANY.company, stock_enabled: false },
    });
    vi.mocked(api.updateCompany).mockResolvedValue(K1_COMPANY.company);
    await mount(<SettingsView tab="company" onTab={vi.fn()} />);
    await click(button("Turn on"));
    expect(vi.mocked(api.updateCompany).mock.lastCall![0]).toEqual({
      stock_enabled: true,
    });
  });
});
