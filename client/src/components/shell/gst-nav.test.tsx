import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { ROLE_LABELS } from "@/lib/api/auth-types";
import { useUI } from "@/lib/store/ui";
import { host, mount, unmount } from "@/test/dom";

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
const reports = vi.hoisted(() => ({ allowed: true }));
const path = vi.hoisted(() => ({ current: "/gst" }));
vi.mock("@/lib/auth/use-can", () => ({
  useCan: (action: string) => action !== "reports:read" || reports.allowed,
}));
vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn() }),
  usePathname: () => path.current,
}));
vi.mock("@/lib/inbox-queries", () => ({
  useInboxDocuments: () => ({ data: [] }),
}));
vi.mock("@/lib/stock-queries", () => ({ useStockEnabled: () => false }));
vi.mock("@/components/shell/org-switcher", () => ({ OrgSwitcher: () => null }));
vi.mock("@/components/shell/company-switcher", () => ({
  CompanySwitcher: () => null,
}));

const groups = () =>
  [...host.querySelectorAll("nav p")].map((p) => p.textContent);
const gst = () =>
  [...host.querySelectorAll("nav a")].find((a) => a.textContent === "GST returns");
const recon = () =>
  [...host.querySelectorAll("nav a")].find((a) => a.textContent === "Reconciliation");

beforeEach(() => {
  reports.allowed = true;
  path.current = "/gst";
  useUI.setState({ paletteOpen: false });
});
afterEach(() => unmount());

describe("GST navigation (plan 0018 C4)", () => {
  it("shows a GST group with one link to /gst, between Books and Administration", async () => {
    await mount(<Sidebar />);
    const g = groups();
    expect(g.indexOf("GST")).toBe(g.indexOf("Books") + 1);
    expect(g.indexOf("Administration")).toBe(g.indexOf("GST") + 1);
    expect(gst()!.getAttribute("href")).toBe("/gst");
    expect(gst()!.getAttribute("aria-current")).toBe("true");
  });

  it("is offered to every role that holds reports:read", async () => {
    for (const role of Object.keys(ROLE_LABELS)) {
      auth.role = role;
      await mount(<Sidebar />);
      expect(gst(), role).toBeDefined();
    }
  });

  it("is hidden, group heading too, without reports:read", async () => {
    reports.allowed = false;
    await mount(<Sidebar />);
    expect(gst()).toBeUndefined();
    expect(groups()).not.toContain("GST");
  });

  it("lists Reconciliation under GST, right after GST returns (plan 0018 D5)", async () => {
    await mount(<Sidebar />);
    const links = [...host.querySelectorAll("nav a")].map((a) => a.textContent);
    expect(links.indexOf("Reconciliation")).toBe(links.indexOf("GST returns") + 1);
    expect(recon()!.getAttribute("href")).toBe("/gst/reconciliation");
    // the old v1 page is gone from the nav
    expect(host.querySelector('nav a[href="/reconcile"]')).toBeNull();
  });

  it("highlights only the most specific GST link", async () => {
    path.current = "/gst/reconciliation";
    await mount(<Sidebar />);
    expect(recon()!.getAttribute("aria-current")).toBe("true");
    expect(gst()!.getAttribute("aria-current")).toBeNull();
  });

  it("hides Reconciliation without reports:read", async () => {
    reports.allowed = false;
    await mount(<Sidebar />);
    expect(recon()).toBeUndefined();
  });
});
