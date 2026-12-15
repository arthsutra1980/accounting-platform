import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import * as api from "@/lib/api";
import {
  FY_CLOSED,
  FY_NEXT,
  FY_OPEN,
  K1_COMPANY,
  K6_PERIODS,
  K7_OPENING,
  NO_BOOKS,
  OPENING_LEDGERS,
  OPENING_LOCKED,
} from "@/test/fixtures/company";
import { STATE_OPTIONS } from "@/lib/states";
import {
  button,
  choose,
  click,
  field,
  host,
  mount,
  submit,
  type,
  $,
  unmount,
} from "@/test/dom";

import { SettingsView, toSettingsTab, type SettingsTab } from "./settings-view";

vi.mock("@/lib/api", async (original) => ({
  ...(await original<typeof import("@/lib/api")>()),
  getCompany: vi.fn(),
  updateCompany: vi.fn(),
  listFinancialYears: vi.fn(),
  listPeriods: vi.fn(),
  createFinancialYear: vi.fn(),
  lockPeriod: vi.fn(),
  unlockPeriod: vi.fn(),
  closeFinancialYear: vi.fn(),
  lockFinancialYear: vi.fn(),
  getOpeningBalances: vi.fn(),
  setOpeningBalances: vi.fn(),
  listLedgers: vi.fn(),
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
const auth = vi.hoisted(() => ({ role: "org_admin" as string | null }));
vi.mock("@/lib/auth/auth-context", () => ({
  useAuth: () => ({
    activeCompany: { id: "c1", name: "Sunrise Enterprise", role: auth.role },
    activeOrg: null,
  }),
}));
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

beforeEach(() => {
  auth.role = "org_admin";
  vi.mocked(api.getCompany).mockReset().mockResolvedValue(K1_COMPANY);
  vi.mocked(api.listFinancialYears).mockReset().mockResolvedValue([]);
  vi.mocked(api.updateCompany).mockReset();
  vi.mocked(api.listPeriods).mockReset().mockResolvedValue(K6_PERIODS);
  vi.mocked(api.createFinancialYear).mockReset();
  vi.mocked(api.lockPeriod).mockReset();
  vi.mocked(api.closeFinancialYear).mockReset();
  vi.mocked(api.lockFinancialYear).mockReset();
});
afterEach(() => unmount());

const tabs = () =>
  [...host.querySelectorAll('[role="tab"]')].map((t) => [
    t.textContent,
    t.getAttribute("aria-selected"),
  ]);

describe("Settings shell (FE2)", () => {
  it("renders the four tabs and switches through onTab", async () => {
    const onTab = vi.fn();
    await mount(<SettingsView tab="company" onTab={onTab} />);
    expect(tabs()).toEqual([
      ["Company", "true"],
      ["Financial years", "false"],
      ["Opening balances", "false"],
      ["Companies", "false"],
    ]);
    await click(button("Financial years"));
    expect(onTab).toHaveBeenCalledWith("financial-years");
  });

  it("maps ?tab= to a known tab", () => {
    expect(toSettingsTab("opening-balances")).toBe("opening-balances");
    expect(toSettingsTab("nope")).toBe<SettingsTab>("company");
    expect(toSettingsTab(null)).toBe("company");
  });

  it("shows the profile to an auditor without the Edit control", async () => {
    auth.role = "auditor";
    await mount(<SettingsView tab="company" onTab={vi.fn()} />);
    expect(host.textContent).toContain("29AAAAA0000A1ZY");
    expect(host.textContent).toContain("29 · Karnataka");
    expect(button("Edit")).toBeUndefined();
  });

  it("offers Edit to an org admin", async () => {
    await mount(<SettingsView tab="company" onTab={vi.fn()} />);
    expect(button("Edit")).toBeDefined();
  });
});

describe("GST filing frequency (plan 0018 C-C1)", () => {
  it("is shown read-only to an auditor", async () => {
    auth.role = "auditor";
    await mount(<SettingsView tab="company" onTab={vi.fn()} />);
    expect(host.textContent).toContain("GST filing frequency");
    expect(host.textContent).toContain("Monthly");
    expect(host.querySelector('[name="gst_filing_frequency"]')).toBeNull();
  });

  it("an org admin changes it, sending only that key", async () => {
    vi.mocked(api.updateCompany).mockResolvedValue({
      ...K1_COMPANY.company,
      gst_filing_frequency: "quarterly",
    });
    await mount(<SettingsView tab="company" onTab={vi.fn()} />);
    const sel = field<HTMLSelectElement>("gst_filing_frequency");
    expect([...sel.options].map((o) => o.value)).toEqual(["monthly", "quarterly"]);
    expect(sel.value).toBe("monthly");
    await choose("gst_filing_frequency", "quarterly");
    expect(api.updateCompany).toHaveBeenCalledWith({
      gst_filing_frequency: "quarterly",
    });
  });

  it("a company from before the setting reads as monthly", async () => {
    const { gst_filing_frequency: _drop, ...old } = K1_COMPANY.company;
    void _drop;
    vi.mocked(api.getCompany).mockResolvedValue({
      ...K1_COMPANY,
      company: old as typeof K1_COMPANY.company,
    });
    await mount(<SettingsView tab="company" onTab={vi.fn()} />);
    expect(field<HTMLSelectElement>("gst_filing_frequency").value).toBe("monthly");
  });
});

describe("Company tab (FE3)", () => {
  async function openEditor() {
    await mount(<SettingsView tab="company" onTab={vi.fn()} />);
    await click(button("Edit"));
  }

  it("saves only the changed keys", async () => {
    vi.mocked(api.updateCompany).mockResolvedValue({
      ...K1_COMPANY.company,
      pan: "BBBBB1111B",
    });
    await openEditor();
    await type("pan", "bbbbb1111b");
    await type("address", "1 Residency Rd");
    await submit(host.querySelector("form"));
    expect(api.updateCompany).toHaveBeenCalledWith({
      pan: "BBBBB1111B",
      address: "1 Residency Rd",
    });
    // back to the read view
    expect(button("Edit")).toBeDefined();
  });

  it("a GSTIN fills the state; the server derives it, so it isn't sent", async () => {
    vi.mocked(api.updateCompany).mockResolvedValue(K1_COMPANY.company);
    await openEditor();
    await type("gstin", "27aaaaa0000a1z5");
    expect(field<HTMLSelectElement>("state_code").value).toBe("27");
    expect(field<HTMLSelectElement>("state_code").disabled).toBe(true);
    await submit(host.querySelector("form"));
    expect(api.updateCompany).toHaveBeenCalledWith({
      gstin: "27AAAAA0000A1Z5",
    });
  });

  it("shows a 409 detail inline and stays on the form", async () => {
    vi.mocked(api.updateCompany).mockRejectedValue(
      new api.ApiError(
        "conflict",
        409,
        "The state can't change once vouchers are posted"
      )
    );
    await openEditor();
    await type("name", "Sunrise Traders");
    await submit(host.querySelector("form"));
    expect(host.querySelector('[role="alert"]')?.textContent).toBe(
      "The state can't change once vouchers are posted"
    );
    expect(field("name")).toBeTruthy();
  });

  it("unchanged → nothing is sent", async () => {
    await openEditor();
    await submit(host.querySelector("form"));
    expect(api.updateCompany).not.toHaveBeenCalled();
  });

  it("states are listed by code, 01 → 38 then 97", () => {
    const codes = STATE_OPTIONS.map((s) => s.code);
    expect(codes[0]).toBe("01");
    expect(codes.at(-2)).toBe("38");
    expect(codes.at(-1)).toBe("97");
    expect([...codes].sort()).toEqual(codes);
  });
});

describe("Financial years tab (FE4)", () => {
  const dialog = () => $<HTMLElement>('[role="dialog"]');
  const yearsTab = () =>
    mount(<SettingsView tab="financial-years" onTab={vi.fn()} />);

  it("no books: Set up books posts the suggested Apr–Mar year", async () => {
    vi.mocked(api.getCompany).mockResolvedValue(NO_BOOKS);
    vi.mocked(api.createFinancialYear).mockResolvedValue({
      id: "fy-1",
      start_date: "2026-04-01",
      end_date: "2027-03-31",
      label: "FY 2026-27",
      status: "open",
    });
    vi.useFakeTimers({ toFake: ["Date"] });
    vi.setSystemTime(new Date("2026-12-01T10:00:00"));
    await yearsTab();
    await click(button("Set up books"));
    await submit(dialog()!.querySelector("form"));
    vi.useRealTimers();
    expect(api.createFinancialYear).toHaveBeenCalledWith({
      label: "FY 2026-27",
      start_date: "2026-04-01",
      end_date: "2027-03-31",
    });
    expect(dialog()).toBeNull();
  });

  it("no books, no periods:manage: asks for the admin", async () => {
    auth.role = "accountant";
    vi.mocked(api.getCompany).mockResolvedValue(NO_BOOKS);
    await yearsTab();
    expect(button("Set up books")).toBeUndefined();
    expect(host.textContent).toContain("Ask your admin to set up the books");
  });

  it("lists years with status and earliest tag; next year suggested after the latest", async () => {
    vi.mocked(api.listFinancialYears).mockResolvedValue([FY_NEXT, FY_OPEN]);
    vi.mocked(api.createFinancialYear).mockRejectedValue(
      new api.ApiError("x", 422, "start must be the day after FY 2027-28 ends")
    );
    await yearsTab();
    const rows = [...host.querySelectorAll("[data-fy]")].map((r) =>
      r.getAttribute("data-fy")
    );
    expect(rows).toEqual(["fy-1", "fy-2"]);
    expect($("[data-fy=fy-1]")!.textContent).toContain("earliest");
    await click(button("Create next year"));
    expect(field<HTMLInputElement>("fyStart").value).toBe("2028-04-01");
    expect(field<HTMLInputElement>("fyLabel").value).toBe("FY 2028-29");
    await submit(dialog()!.querySelector("form"));
    expect(dialog()!.textContent).toContain(
      "start must be the day after FY 2027-28 ends"
    );
  });

  it("auditor: no create / close / lock / month controls", async () => {
    auth.role = "auditor";
    vi.mocked(api.listFinancialYears).mockResolvedValue([FY_OPEN]);
    await yearsTab();
    expect(button("Create next year")).toBeUndefined();
    expect(button("Close year")).toBeUndefined();
    await click(button("FY 2026-27"));
    expect(host.querySelectorAll("[data-month]")).toHaveLength(12);
    expect(button("Lock")).toBeUndefined();
  });

  it("locks a month with a reason", async () => {
    vi.mocked(api.listFinancialYears).mockResolvedValue([FY_OPEN]);
    vi.mocked(api.lockPeriod).mockResolvedValue(K6_PERIODS[0]);
    await yearsTab();
    await click(button("FY 2026-27"));
    const apr = $("[data-month='1']")!;
    expect($("[data-month='9']")!.textContent).toContain("Unlock");
    await click(button("Lock", apr));
    await type("periodReason", "GST filed");
    await submit(dialog()!.querySelector("form"));
    expect(api.lockPeriod).toHaveBeenCalledWith("fy-1", 1, "GST filed");
  });

  it("Close year needs the next year, then closes into it", async () => {
    vi.mocked(api.listFinancialYears).mockResolvedValue([FY_OPEN]);
    await yearsTab();
    await click(button("Close year"));
    expect(dialog()!.textContent).toContain("Create the next year first");
    expect(button("Close year", dialog()!)!.disabled).toBe(true);

    vi.mocked(api.listFinancialYears).mockResolvedValue([FY_OPEN, FY_NEXT]);
    vi.mocked(api.closeFinancialYear).mockResolvedValue({ opening_voucher: null });
    await yearsTab();
    await click(button("Close year"));
    await submit(dialog()!.querySelector("form"));
    expect(api.closeFinancialYear).toHaveBeenCalledWith("fy-1", "fy-2");
  });

  it("Final lock: fy:finalize only, on a closed year, typed label + reason", async () => {
    vi.mocked(api.listFinancialYears).mockResolvedValue([FY_CLOSED, FY_NEXT]);
    auth.role = "finance_manager";
    await yearsTab();
    expect(button("Final lock")).toBeUndefined();

    auth.role = "ca_professional";
    vi.mocked(api.lockFinancialYear).mockResolvedValue({
      ...FY_CLOSED,
      status: "locked",
    });
    await yearsTab();
    await click(button("Final lock"));
    const confirm = () => button("Lock for good", dialog()!)!;
    expect(confirm().disabled).toBe(true);
    await type("confirmLabel", "FY 2026-27");
    expect(confirm().disabled).toBe(true); // reason still missing
    await type("lockReason", "Audit signed off");
    expect(confirm().disabled).toBe(false);
    await submit(dialog()!.querySelector("form"));
    expect(api.lockFinancialYear).toHaveBeenCalledWith("fy-1", {
      confirm_label: "FY 2026-27",
      reason: "Audit signed off",
    });
  });
});

describe("Opening balances tab (FE5)", () => {
  const openingTab = () =>
    mount(<SettingsView tab="opening-balances" onTab={vi.fn()} />);
  const groups = () =>
    [...host.querySelectorAll("tbody[data-group]")].map((g) => [
      g.getAttribute("data-group"),
      [...g.querySelectorAll("td:first-child")].map(
        (td) => td.firstChild?.textContent
      ),
    ]);

  beforeEach(() => {
    vi.mocked(api.listFinancialYears).mockResolvedValue([FY_OPEN, FY_NEXT]);
    vi.mocked(api.listLedgers).mockReset().mockResolvedValue(OPENING_LEDGERS);
    vi.mocked(api.getOpeningBalances)
      .mockReset()
      .mockResolvedValue({
        ...K7_OPENING.opening,
        voucher_id: null,
        lines: [],
      });
    vi.mocked(api.setOpeningBalances).mockReset();
  });

  it("offers balance-sheet ledgers grouped by kind, never the difference ledger", async () => {
    await openingTab();
    expect(api.getOpeningBalances).toHaveBeenCalledWith("fy-1"); // earliest
    expect(groups()).toEqual([
      ["cash", ["Cash"]],
      ["bank", ["HDFC Current A/c"]],
      ["customer", ["Acme Traders"]],
      ["supplier", ["Sunrise Supplies"]],
      ["other", ["Capital", "Output IGST"]],
    ]);
  });

  it("saves the full set, and renders the difference from the response", async () => {
    vi.mocked(api.getOpeningBalances).mockResolvedValue(K7_OPENING.opening);
    const saved = {
      ...K7_OPENING.opening,
      voucher_id: "v-open-2",
      total_debit: "80000.00",
      total_credit: "75000.00",
    };
    vi.mocked(api.setOpeningBalances).mockImplementation(async () => {
      // the refetch after saving reads the same new opening
      vi.mocked(api.getOpeningBalances).mockResolvedValue(saved);
      return saved;
    });
    await openingTab();
    // prefilled from the live opening
    expect(field<HTMLInputElement>("debit-l-cash").value).toBe("50000.00");
    await type("debit-l-hdfc", "20,000");
    await type("debit-l-acme", "10000");
    await type("credit-l-capital", "75000");
    await submit(host.querySelector("form"));
    expect(api.setOpeningBalances).toHaveBeenCalledWith("fy-1", {
      lines: [
        { ledger_id: "l-cash", debit: "50000.00", credit: "0.00" },
        { ledger_id: "l-hdfc", debit: "20000.00", credit: "0.00" },
        { ledger_id: "l-acme", debit: "10000.00", credit: "0.00" },
        { ledger_id: "l-capital", debit: "0.00", credit: "75000.00" },
      ],
    });
    // totals + difference are the server's figures, as sent back
    expect($("[data-total=debit]")!.textContent).toBe("₹80,000.00");
    expect($("[data-total=credit]")!.textContent).toBe("₹75,000.00");
    const diff = $("[data-difference]")!.textContent;
    expect(diff).toContain("Opening Balance Difference");
    expect(diff).toContain("₹5,000.00");
  });

  it("a line with both sides is refused before sending", async () => {
    await openingTab();
    await type("debit-l-cash", "100");
    await type("credit-l-cash", "50");
    await submit(host.querySelector("form"));
    expect(api.setOpeningBalances).not.toHaveBeenCalled();
    expect(host.querySelector('[role="alert"]')?.textContent).toContain(
      "Cash: enter a debit or a credit, not both."
    );
  });

  it("shows the server's 422 inline", async () => {
    vi.mocked(api.setOpeningBalances).mockRejectedValue(
      new api.ApiError("x", 422, "Cash cannot open in credit")
    );
    await openingTab();
    await type("credit-l-cash", "100");
    await submit(host.querySelector("form"));
    expect(host.querySelector('[role="alert"]')?.textContent).toBe(
      "Cash cannot open in credit"
    );
  });

  it("not editable: shows the reason and no inputs", async () => {
    vi.mocked(api.getOpeningBalances).mockResolvedValue(OPENING_LOCKED);
    await openingTab();
    expect(host.textContent).toContain(
      "Opening balances for this year come from closing the previous year"
    );
    expect(host.querySelector("input")).toBeNull();
    expect(button("Save opening balances")).toBeUndefined();
  });

  it("an accountant (no periods:manage) only reads", async () => {
    auth.role = "accountant";
    vi.mocked(api.getOpeningBalances).mockResolvedValue(K7_OPENING.opening);
    await openingTab();
    expect(host.querySelector("input")).toBeNull();
    expect(host.textContent).toContain("Cash");
  });
});
