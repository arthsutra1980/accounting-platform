import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import * as api from "@/lib/api";
import { K1_COMPANY } from "@/test/fixtures/company";
import { STATE_OPTIONS } from "@/lib/states";
import {
  button,
  click,
  field,
  host,
  mount,
  submit,
  type,
  unmount,
} from "@/test/dom";

import { SettingsView, toSettingsTab, type SettingsTab } from "./settings-view";

vi.mock("@/lib/api", async (original) => ({
  ...(await original<typeof import("@/lib/api")>()),
  getCompany: vi.fn(),
  updateCompany: vi.fn(),
  listFinancialYears: vi.fn(),
  listPeriods: vi.fn(),
  getOpeningBalances: vi.fn(),
  setOpeningBalances: vi.fn(),
  listLedgers: vi.fn(),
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
});
afterEach(() => unmount());

const tabs = () =>
  [...host.querySelectorAll('[role="tab"]')].map((t) => [
    t.textContent,
    t.getAttribute("aria-selected"),
  ]);

describe("Settings shell (FE2)", () => {
  it("renders the three tabs and switches through onTab", async () => {
    const onTab = vi.fn();
    await mount(<SettingsView tab="company" onTab={onTab} />);
    expect(tabs()).toEqual([
      ["Company", "true"],
      ["Financial years", "false"],
      ["Opening balances", "false"],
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
    expect(api.updateCompany).toHaveBeenCalledWith({ gstin: "27AAAAA0000A1Z5" });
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
