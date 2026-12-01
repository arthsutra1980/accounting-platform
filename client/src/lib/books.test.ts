import { describe, expect, it } from "vitest";

import { can } from "./auth/permissions";
import {
  defaultFinancialYear,
  groupByNature,
  indianFinancialYear,
  nextFinancialYear,
  ledgerMap,
  partyName,
  voucherTotals,
} from "./books";
import { LEDGERS, TRIAL_BALANCE, VOUCHER } from "@/test/fixtures/books";

describe("financial years", () => {
  it("splits at 1 April", () => {
    expect(indianFinancialYear("2027-03-31")).toEqual({
      label: "FY 2026-27",
      start_date: "2026-04-01",
      end_date: "2027-03-31",
    });
    expect(indianFinancialYear("2027-04-01")?.label).toBe("FY 2027-28");
    expect(indianFinancialYear("")).toBeNull();
  });

  it("suggests the year after the latest one (a form default)", () => {
    expect(nextFinancialYear("2027-03-31")).toEqual({
      label: "FY 2027-28",
      start_date: "2027-04-01",
      end_date: "2028-03-31",
    });
    expect(nextFinancialYear("2026-12-31")).toEqual({
      label: "FY 2027-28",
      start_date: "2027-01-01",
      end_date: "2027-12-31",
    });
    expect(nextFinancialYear("")).toBeNull();
  });

  it("defaults to the year containing today, else the latest", () => {
    const y = (id: string, start: string, end: string) => ({
      id,
      label: id,
      start_date: start,
      end_date: end,
      status: "open" as const,
      is_earliest: false,
      opening: { status: "none" as const, voucher_id: null },
    });
    const years = [
      y("old", "2025-04-01", "2026-03-31"),
      y("next", "2027-04-01", "2028-03-31"),
    ];
    expect(defaultFinancialYear(years, "2025-08-01")?.id).toBe("old");
    expect(defaultFinancialYear(years, "2030-01-01")?.id).toBe("next");
    expect(defaultFinancialYear([], "2030-01-01")).toBeNull();
  });
});

describe("trial balance grouping", () => {
  it("orders groups by nature with exact subtotals", () => {
    const groups = groupByNature(TRIAL_BALANCE.lines);
    expect(groups.map((g) => [g.label, g.debit, g.credit])).toEqual([
      ["Assets", "9000.00", "0.00"],
      ["Liabilities", "0.00", "59000.00"],
      ["Expenses", "50000.00", "0.00"],
    ]);
  });
});

describe("voucher helpers", () => {
  it("checks a voucher balances to the paisa", () => {
    expect(voucherTotals(VOUCHER)).toEqual({
      debit: "59000.00",
      credit: "59000.00",
      balanced: true,
    });
    const off = {
      lines: VOUCHER.lines.map((l, i) =>
        i === 1 ? { ...l, debit: "4500.01" } : l
      ),
    };
    expect(voucherTotals(off).balanced).toBe(false);
    expect(voucherTotals({ lines: [] }).balanced).toBe(false);
  });

  it("finds the party from the line on a party ledger", () => {
    expect(partyName(VOUCHER, ledgerMap(LEDGERS))).toBe(
      "Acme Supplies Pvt Ltd"
    );
    expect(partyName(VOUCHER, ledgerMap(LEDGERS.slice(0, 3)))).toBeNull();
  });
});

describe("permissions mirror", () => {
  it("lets makers draft but not post, and auditors do neither", () => {
    expect(can("accountant", "vouchers:write")).toBe(true);
    expect(can("accountant", "vouchers:post")).toBe(false);
    expect(can("auditor", "vouchers:write")).toBe(false);
    expect(can("org_admin", "periods:manage")).toBe(true);
    // unknown role: show the action, the server decides
    expect(can(null, "vouchers:post")).toBe(true);
  });
});
