import { act } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { Role } from "@/lib/api/auth-types";
import { ROLE_LABELS } from "@/lib/api/auth-types";
import { can } from "@/lib/auth/permissions";
import { useUI } from "@/lib/store/ui";
import { button, click, host, mount, unmount } from "@/test/dom";

import { CommandPalette } from "./command-palette";
import { Sidebar } from "./sidebar";

const auth = vi.hoisted(() => ({ role: "auditor" as string }));
vi.mock("@/lib/auth/auth-context", () => ({
  useAuth: () => ({
    user: { name: "Asha Rao" },
    activeOrg: { id: "o1", name: "Org", role: null, companies: [] },
    activeCompany: { id: "c1", name: "Co", role: auth.role },
    isAdmin: false,
    logout: vi.fn(),
  }),
}));
// no role the app knows lacks reports:read, so the gate is switched here
const reports = vi.hoisted(() => ({ allowed: true }));
vi.mock("@/lib/auth/use-can", () => ({
  useCan: (action: string) => action !== "reports:read" || reports.allowed,
}));
const router = vi.hoisted(() => ({ push: vi.fn() }));
vi.mock("next/navigation", () => ({
  useRouter: () => router,
  usePathname: () => "/books/day-book",
}));
vi.mock("@/lib/inbox-queries", () => ({
  useInboxDocuments: () => ({ data: [] }),
}));
vi.mock("@/lib/stock-queries", () => ({ useStockEnabled: () => false }));
vi.mock("@/components/shell/org-switcher", () => ({ OrgSwitcher: () => null }));
vi.mock("@/components/shell/company-switcher", () => ({
  CompanySwitcher: () => null,
}));

const REPORTS = [
  ["Day book", "/books/day-book"],
  ["Profit & Loss", "/books/profit-and-loss"],
  ["Balance sheet", "/books/balance-sheet"],
];
const links = () =>
  [...host.querySelectorAll("nav a")].map((a) => [
    a.textContent!,
    a.getAttribute("href")!,
  ]);

beforeEach(() => {
  reports.allowed = true;
  router.push.mockReset();
  useUI.setState({ paletteOpen: false });
});
afterEach(() => unmount());

describe("Reports navigation (plan 0014)", () => {
  it("every role the app knows holds reports:read, as in the engine", () => {
    for (const role of Object.keys(ROLE_LABELS) as Role[])
      expect(can(role, "reports:read")).toBe(true);
  });

  it("lists the reports in Books, between Trial balance and Vouchers", async () => {
    await mount(<Sidebar />);
    const all = links();
    const at = all.findIndex(([label]) => label === "Trial balance");
    expect(all.slice(at + 1, at + 4)).toEqual(REPORTS);
    expect(all[at + 4][0]).toBe("Vouchers");
  });

  it("offers them in the command palette", async () => {
    for (const [label, href] of REPORTS) {
      act(() => useUI.setState({ paletteOpen: true }));
      await mount(<CommandPalette />);
      await click(button(`Go to ${label}`));
      expect(router.push).toHaveBeenLastCalledWith(href);
    }
  });

  it("hides them without reports:read, leaving the other pages", async () => {
    reports.allowed = false;
    await mount(<Sidebar />);
    const labels = links().map(([label]) => label);
    for (const [label] of REPORTS) expect(labels).not.toContain(label);
    expect(labels).toContain("Trial balance");

    act(() => useUI.setState({ paletteOpen: true }));
    await mount(<CommandPalette />);
    expect(button("Go to Trial balance")).toBeDefined();
    for (const [label] of REPORTS)
      expect(button(`Go to ${label}`)).toBeUndefined();
  });
});
