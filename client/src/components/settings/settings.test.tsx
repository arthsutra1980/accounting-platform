import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import * as api from "@/lib/api";
import { K1_COMPANY } from "@/test/fixtures/company";
import { button, click, host, mount, unmount } from "@/test/dom";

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
