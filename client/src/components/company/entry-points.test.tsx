import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { SettingsView } from "@/components/settings/settings-view";
import { CompanySwitcher } from "@/components/shell/company-switcher";
import type { CompanyRef, Role } from "@/lib/api/auth-types";
import { useUI } from "@/lib/store/ui";
import { $, button, click, host, mount, unmount } from "@/test/dom";

const auth = vi.hoisted(() => ({
  role: "org_admin" as string | null,
  companies: [] as unknown[],
  active: null as unknown,
  switchCompany: vi.fn(),
}));
vi.mock("@/lib/auth/auth-context", () => ({
  useAuth: () => ({
    activeOrg: { id: "o1", role: auth.role, companies: auth.companies },
    activeCompany: auth.active,
    switchCompany: auth.switchCompany,
  }),
}));
vi.mock("@/lib/api/retention", async (original) => ({
  ...(await original<typeof import("@/lib/api/retention")>()),
  getOrgRetention: vi.fn().mockResolvedValue({
    years: 8,
    choices: [8, 10, 12],
    can_edit: false,
    following_companies: 1,
  }),
}));
vi.mock("sonner", () => ({ toast: { error: vi.fn() } }));

const COMPANIES: CompanyRef[] = [
  {
    id: "c2",
    name: "Kiran Stores",
    gstin: "",
    state_code: "29",
    registration_type: "Unregistered",
    gst_filing_frequency: "monthly",
    role: "org_admin",
  },
  {
    id: "c1",
    name: "Mehra Traders",
    gstin: "27AAPFU0939F1ZV",
    state_code: "27",
    registration_type: "Regular",
    gst_filing_frequency: "quarterly",
    role: "org_admin",
  },
];

beforeEach(() => {
  auth.role = "org_admin";
  auth.companies = COMPANIES;
  auth.active = COMPANIES[1];
  auth.switchCompany.mockReset().mockResolvedValue(undefined);
  useUI.setState({ addCompanyOpen: false, sidebarOpen: true });
});
afterEach(() => unmount());

const visibility: [Role | null, boolean][] = [
  ["org_admin", true],
  ["business_owner", true],
  ["platform_admin", true],
  ["accountant", false],
  [null, false],
];

describe("switcher button (FE3)", () => {
  it.each(visibility)("role %s → offered: %s", async (role, offered) => {
    auth.role = role;
    await mount(<CompanySwitcher />);
    expect(!!button("Add company")).toBe(offered);
    expect($("select")).not.toBeNull();
  });

  it("opens the dialog and closes the drawer", async () => {
    await mount(<CompanySwitcher />);
    await click(button("Add company"));
    expect(useUI.getState()).toMatchObject({
      addCompanyOpen: true,
      sidebarOpen: false,
    });
  });

  it("is there with no company yet", async () => {
    auth.companies = [];
    auth.active = null;
    await mount(<CompanySwitcher />);
    expect($("select")).toBeNull();
    expect(button("Add company")).toBeDefined();
  });

  it("renders nothing with no company and no permission", async () => {
    auth.companies = [];
    auth.active = null;
    auth.role = null;
    await mount(<CompanySwitcher />);
    expect(host.innerHTML).toBe("");
  });
});

describe("Settings › Companies (FE3)", () => {
  const open = () => mount(<SettingsView tab="companies" onTab={vi.fn()} />);
  const rows = () =>
    [...host.querySelectorAll("tbody tr")].map((r) =>
      [...r.querySelectorAll("td")].map((d) => d.textContent)
    );

  it("lists the companies and marks the current one", async () => {
    await open();
    expect(rows()).toEqual([
      [
        "Kiran Stores",
        "Unregistered",
        "29 · Karnataka",
        "Unregistered",
        "—",
        "Switch to",
      ],
      [
        "Mehra Traders",
        "27AAPFU0939F1ZV",
        "27 · Maharashtra",
        "Regular",
        "Quarterly (QRMP)",
        "Current",
      ],
    ]);
  });

  it("switches company", async () => {
    await open();
    await click(button("Switch to"));
    expect(auth.switchCompany).toHaveBeenCalledWith("c2");
  });

  it.each(visibility)("role %s → Add company: %s", async (role, offered) => {
    auth.role = role;
    await open();
    expect(!!button("Add company")).toBe(offered);
    expect(rows()).toHaveLength(2);
  });

  it("works with no active company, and opens the dialog", async () => {
    auth.companies = [];
    auth.active = null;
    await open();
    expect(host.textContent).toContain("No companies yet.");
    await click(button("Add company"));
    expect(useUI.getState().addCompanyOpen).toBe(true);
  });
});
