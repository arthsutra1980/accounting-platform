import { afterEach, describe, expect, it, vi } from "vitest";

import {
  closeFinancialYear,
  getCompany,
  getOpeningBalances,
  listPeriods,
  lockFinancialYear,
  lockPeriod,
  previewEntry,
  setOpeningBalances,
  unlockPeriod,
  updateCompany,
} from "@/lib/api";
import { can } from "@/lib/auth/permissions";
import {
  K1_COMPANY,
  K6_PERIODS,
  K7_OPENING,
  paymentWith,
  K9_BLOCK,
} from "@/test/fixtures/company";

const json = (status: number, body: unknown) =>
  new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });

function mockFetch(status: number, body: unknown) {
  const fetch = vi.fn().mockResolvedValue(json(status, body));
  vi.stubGlobal("fetch", fetch);
  return fetch;
}
const sent = (fetch: ReturnType<typeof vi.fn>) => {
  const [url, init] = fetch.mock.calls[0];
  return {
    url: String(url).replace(/^https?:\/\/[^/]+/, ""),
    method: init?.method ?? "GET",
    body: init?.body ? JSON.parse(init.body) : undefined,
  };
};

afterEach(() => vi.unstubAllGlobals());

describe("company setup API (plan 0010 contract v1)", () => {
  it("getCompany returns the K1 example unchanged", async () => {
    const fetch = mockFetch(200, K1_COMPANY);
    await expect(getCompany()).resolves.toEqual(K1_COMPANY);
    expect(sent(fetch)).toMatchObject({
      url: "/api/v1/company",
      method: "GET",
    });
  });

  it("updateCompany PATCHes only the given keys and unwraps K2", async () => {
    const fetch = mockFetch(200, { company: K1_COMPANY.company });
    await expect(updateCompany({ pan: "AAAAA0000A" })).resolves.toEqual(
      K1_COMPANY.company
    );
    expect(sent(fetch)).toEqual({
      url: "/api/v1/company",
      method: "PATCH",
      body: { pan: "AAAAA0000A" },
    });
  });

  it("updateCompany surfaces a 409 detail", async () => {
    mockFetch(409, {
      detail: "Another company in this organization has this GSTIN",
    });
    await expect(updateCompany({ gstin: "x" })).rejects.toMatchObject({
      status: 409,
      detail: "Another company in this organization has this GSTIN",
    });
  });

  it("getOpeningBalances returns the K7 example unchanged", async () => {
    const fetch = mockFetch(200, K7_OPENING);
    await expect(getOpeningBalances("fy-1")).resolves.toEqual(
      K7_OPENING.opening
    );
    expect(sent(fetch).url).toBe(
      "/api/v1/financial-years/fy-1/opening-balances"
    );
  });

  it("setOpeningBalances PUTs the full set (K8)", async () => {
    const fetch = mockFetch(200, K7_OPENING);
    const lines = [{ ledger_id: "l-cash", debit: "50000.00", credit: "0.00" }];
    await setOpeningBalances("fy-1", { lines });
    expect(sent(fetch)).toEqual({
      url: "/api/v1/financial-years/fy-1/opening-balances",
      method: "PUT",
      body: { lines },
    });
  });

  it("previewEntry keeps the K9 balance_checks unchanged", async () => {
    const preview = paymentWith(K9_BLOCK);
    mockFetch(200, { preview });
    const got = await previewEntry({
      type: "payment",
      fy_id: "fy-1",
      date: "2026-12-01",
      amount: "2500.00",
      cash_bank_ledger_id: "l-cash",
      pay_to: "expense",
      expense_ledger_id: "l-rent",
    });
    expect(got.balance_checks).toEqual([K9_BLOCK]);
  });

  it("period, close and lock routes", async () => {
    let fetch = mockFetch(200, { periods: K6_PERIODS });
    await expect(listPeriods("fy-1")).resolves.toEqual(K6_PERIODS);
    expect(sent(fetch).url).toBe("/api/v1/financial-years/fy-1/periods");

    fetch = mockFetch(200, { period: K6_PERIODS[8] });
    await lockPeriod("fy-1", 9, "GST filed");
    expect(sent(fetch)).toEqual({
      url: "/api/v1/financial-years/fy-1/periods/9/lock",
      method: "POST",
      body: { reason: "GST filed" },
    });

    fetch = mockFetch(200, { period: K6_PERIODS[8] });
    await unlockPeriod("fy-1", 9);
    expect(sent(fetch)).toMatchObject({
      url: "/api/v1/financial-years/fy-1/periods/9/unlock",
      body: {},
    });

    fetch = mockFetch(200, { opening_voucher: null });
    await closeFinancialYear("fy-1", "fy-2");
    expect(sent(fetch)).toMatchObject({
      url: "/api/v1/financial-years/fy-1/close",
      body: { new_fy_id: "fy-2" },
    });

    fetch = mockFetch(200, { financial_year: {} });
    await lockFinancialYear("fy-1", {
      confirm_label: "FY 2026-27",
      reason: "Audit done",
    });
    expect(sent(fetch)).toMatchObject({
      url: "/api/v1/financial-years/fy-1/lock",
      body: { confirm_label: "FY 2026-27", reason: "Audit done" },
    });
  });
});

describe("permissions mirror services/authz.py", () => {
  it("org:manage is org_admin / platform_admin only", () => {
    expect(can("org_admin", "org:manage")).toBe(true);
    expect(can("platform_admin", "org:manage")).toBe(true);
    expect(can("ca_professional", "org:manage")).toBe(false);
    expect(can("business_owner", "org:manage")).toBe(false);
  });

  it("fy:finalize adds the CA, not other checkers", () => {
    expect(can("org_admin", "fy:finalize")).toBe(true);
    expect(can("ca_professional", "fy:finalize")).toBe(true);
    expect(can("finance_manager", "fy:finalize")).toBe(false);
    expect(can("auditor", "fy:finalize")).toBe(false);
  });
});
