import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import * as api from "@/lib/api";
import { ApiError } from "@/lib/api/errors";
import { readGstParams } from "@/lib/gst";
import { FY_OPEN } from "@/test/fixtures/company";
import { GSTR3B, MONTHLY } from "@/test/fixtures/gst";
import { $, host, mount, unmount } from "@/test/dom";

import { GstView } from "./gst-view";

vi.mock("@/lib/api", async (original) => ({
  ...(await original<typeof import("@/lib/api")>()),
  getGstPeriods: vi.fn(),
  getGstr3b: vi.fn(),
  getGstExceptions: vi.fn(),
  listFinancialYears: vi.fn(),
}));
vi.mock("@/lib/auth/auth-context", () => ({
  useAuth: () => ({
    activeCompany: { id: "c1", name: "Sunrise Enterprise", role: "auditor" },
    activeOrg: null,
  }),
}));

const RECON = {
  ...GSTR3B,
  "4": {
    a5: { igst: "1000.00", cgst: "3000.00", sgst: "3000.00", cess: "0.00" },
    b2: { igst: "0.00", cgst: "0.00", sgst: "0.00", cess: "0.00" },
    d: { igst: "0.00", cgst: "0.00", sgst: "0.00", cess: "0.00" },
    net: { igst: "1000.00", cgst: "3000.00", sgst: "3000.00", cess: "0.00" },
  },
  itc_basis: "reconciliation" as const,
  itc_run_id: "run-2",
};

const mountTab = () =>
  mount(
    <GstView
      params={readGstParams(new URLSearchParams("tab=gstr3b&period=2026-05"))}
      onChange={() => {}}
      today={() => "2026-05-17"}
    />
  );
const row = (label: string) =>
  [...host.querySelectorAll('section[data-section="4"] tr[data-row]')]
    .find((r) => r.textContent?.includes(label))!;
const cells = (r: Element) => [...r.querySelectorAll("td")].map((c) => c.textContent);

beforeEach(() => {
  vi.mocked(api.getGstPeriods).mockReset().mockResolvedValue(MONTHLY);
  vi.mocked(api.listFinancialYears).mockReset().mockResolvedValue([FY_OPEN]);
  vi.mocked(api.getGstExceptions).mockReset().mockResolvedValue([]);
  vi.mocked(api.getGstr3b)
    .mockReset()
    .mockImplementation(async (_p, basis) => (basis ? RECON : GSTR3B));
});
afterEach(() => unmount());

describe("GSTR-3B ITC as per reconciliation (plan 0018 D-C7)", () => {
  it("asks for the reconciliation basis next to the books one", async () => {
    await mountTab();
    expect(api.getGstr3b).toHaveBeenCalledWith("2026-05");
    expect(api.getGstr3b).toHaveBeenCalledWith("2026-05", "reconciliation");
  });

  it("shows books and reconciliation columns side by side, books unchanged", async () => {
    await mountTab();
    const head = [...host.querySelectorAll('section[data-section="4"] th')].map((h) => h.textContent);
    expect(head).toContain("IGST (books)");
    expect(head).toContain("IGST (reconciliation)");
    expect(cells(row("(A)(5)"))).toEqual([
      "(A)(5) All other ITC",
      "₹2,000.00", "₹4,000.00", "₹4,000.00", "₹0.00",
      "₹1,000.00", "₹3,000.00", "₹3,000.00", "₹0.00",
    ]);
    // 6.1 still follows the books figure
    expect($('section[data-section="6.1"]')!.textContent).toContain("₹3,000.00");
  });

  it("with no run (409) keeps the books-only table and says so quietly", async () => {
    vi.mocked(api.getGstr3b).mockImplementation(async (_p, basis) => {
      if (basis) throw new ApiError("No reconciliation run for this period", 409, "No reconciliation run for this period");
      return GSTR3B;
    });
    await mountTab();
    expect($("[data-no-recon]")!.textContent).toContain("No reconciliation run for this period");
    const head = [...host.querySelectorAll('section[data-section="4"] th')].map((h) => h.textContent);
    expect(head).toEqual(["Details", "IGST", "CGST", "SGST", "Cess"]);
    // no error panel, no alert
    expect(host.textContent).not.toContain("Couldn't load");
    expect($('[role="alert"]')).toBeNull();
  });
});
