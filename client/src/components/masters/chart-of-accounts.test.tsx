import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import * as api from "@/lib/api";
import { ApiError } from "@/lib/api/errors";
import { FY_NEXT, FY_OPEN } from "@/test/fixtures/company";
import { M1_CHART } from "@/test/fixtures/masters";
import { $, button, choose, click, host, mount, type, unmount } from "@/test/dom";

import { ChartOfAccountsView } from "./chart-of-accounts";

vi.mock("@/lib/api", async (original) => ({
  ...(await original<typeof import("@/lib/api")>()),
  getChartOfAccounts: vi.fn(),
  listFinancialYears: vi.fn(),
}));
const auth = vi.hoisted(() => ({ role: "accountant" as string | null }));
vi.mock("@/lib/auth/auth-context", () => ({
  useAuth: () => ({
    activeCompany: { id: "c1", name: "Sunrise Enterprise", role: auth.role },
    activeOrg: null,
  }),
}));
const router = vi.hoisted(() => ({ push: vi.fn() }));
vi.mock("next/navigation", () => ({ useRouter: () => router }));
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

beforeEach(() => {
  auth.role = "accountant";
  router.push.mockReset();
  vi.mocked(api.getChartOfAccounts)
    .mockReset()
    .mockResolvedValue(M1_CHART.chart);
  vi.mocked(api.listFinancialYears)
    .mockReset()
    .mockResolvedValue([FY_OPEN, FY_NEXT]);
});
afterEach(() => unmount());

const rowNames = () =>
  [...host.querySelectorAll("tbody tr")].map(
    (r) => r.querySelector("td a")?.textContent
  );
const cells = (ledgerId: string) =>
  [...host.querySelectorAll(`tr[data-ledger="${ledgerId}"] td`)].map(
    (c) => c.textContent
  );

describe("Chart of accounts (FE2)", () => {
  it("renders the server's rows and nets in its order, Dr/Cr suffixed", async () => {
    await mount(<ChartOfAccountsView />);
    expect(api.getChartOfAccounts).toHaveBeenCalledWith(null);
    expect(rowNames()).toEqual(M1_CHART.chart.ledgers.map((l) => l.name));
    expect(cells("l-cash")).toEqual([
      "CashSystem",
      "Cash-in-Hand",
      "Asset",
      "₹50,000.00 Dr",
      "₹50,000.00 Dr",
    ]);
    expect(cells("l-hdfc").slice(3)).toEqual(["₹20,000.00 Dr", "₹5,000.00 Cr"]);
    expect(cells("l-rent").slice(3)).toEqual(["Nil", "₹25,000.00 Dr"]);
    expect(host.textContent).toContain("for FY 2026-27");
  });

  it("shows the M1 totals as given (not summed by the client)", async () => {
    await mount(<ChartOfAccountsView />);
    expect($('[data-total="opening"]')!.textContent).toBe(
      "₹80,000.00 Dr₹80,000.00 Cr"
    );
    expect($('[data-total="closing"]')!.textContent).toBe(
      "₹85,000.00 Dr₹85,000.00 Cr"
    );
  });

  it("filters by nature chip and by search", async () => {
    await mount(<ChartOfAccountsView />);
    await click(button("Equity"));
    expect(rowNames()).toEqual(["Capital", "Opening Balance Difference"]);
    await click(button("All"));
    await type("search", "bank");
    expect(rowNames()).toEqual(["HDFC Bank"]);
    await type("search", "zzz");
    expect(host.textContent).toContain("No ledgers match");
  });

  it("opens the statement for a row, carrying the FY", async () => {
    await mount(<ChartOfAccountsView />);
    await click(host.querySelector<HTMLElement>('tr[data-ledger="l-hdfc"]'));
    expect(router.push).toHaveBeenCalledWith(
      "/masters/ledger?ledger=l-hdfc&fy=fy-1"
    );
    expect(
      host.querySelector('tr[data-ledger="l-cash"] a')!.getAttribute("href")
    ).toBe("/masters/ledger?ledger=l-cash&fy=fy-1");
  });

  it("asks the server for a picked year", async () => {
    await mount(<ChartOfAccountsView />);
    await choose("fy", "fy-2");
    expect(api.getChartOfAccounts).toHaveBeenLastCalledWith("fy-2");
  });

  it("shows the set-up-books hint when the company has no year", async () => {
    vi.mocked(api.listFinancialYears).mockResolvedValue([]);
    vi.mocked(api.getChartOfAccounts).mockRejectedValue(
      new ApiError("This company has no financial year yet", 409, "x")
    );
    await mount(<ChartOfAccountsView />);
    expect(host.textContent).toContain("This company has no financial year");
    expect(host.querySelector("table")).toBeNull();
  });

  it("offers a retry when loading fails", async () => {
    vi.mocked(api.getChartOfAccounts).mockRejectedValue(
      new ApiError("boom", 500)
    );
    await mount(<ChartOfAccountsView />);
    expect(host.textContent).toContain("Couldn't load the chart of accounts");
    expect(button("Try again")).toBeDefined();
  });
});
