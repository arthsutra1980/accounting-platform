import { act } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { useUI } from "@/lib/store/ui";
import { button, click, host, mount, unmount } from "@/test/dom";

import { Sidebar } from "./sidebar";

vi.mock("@/lib/auth/auth-context", () => ({
  useAuth: () => ({
    user: { name: "Asha Rao" },
    activeOrg: { id: "o1", name: "Org", role: null, companies: [] },
    activeCompany: { id: "c1", name: "Co", role: "accountant" },
    isAdmin: false,
    logout: vi.fn(),
  }),
}));
vi.mock("@/lib/auth/use-can", () => ({ useCan: () => true }));
const route = vi.hoisted(() => ({ path: "/invoices" }));
vi.mock("next/navigation", () => ({ usePathname: () => route.path }));
vi.mock("@/lib/inbox-queries", () => ({
  useInboxDocuments: () => ({ data: [] }),
}));
const stock = vi.hoisted(() => ({ on: true }));
vi.mock("@/lib/stock-queries", () => ({ useStockEnabled: () => stock.on }));
vi.mock("@/components/shell/org-switcher", () => ({ OrgSwitcher: () => null }));
vi.mock("@/components/shell/company-switcher", () => ({
  CompanySwitcher: () => null,
}));

/** The nav group's entries in DOM order: "Label" for a parent, [label, href] for a link. */
function entries(group: string) {
  const section = [...host.querySelectorAll("nav > div")].find(
    (d) => d.querySelector("p")?.textContent === group
  )!;
  return [...section.querySelectorAll("a, button")].map((el) =>
    el.tagName === "A"
      ? [el.textContent!, el.getAttribute("href")!]
      : el.textContent!
  );
}
const parent = (label: string) => button(label, host.querySelector("nav")!);
const expanded = (label: string) => parent(label)!.getAttribute("aria-expanded");
const current = () =>
  [...host.querySelectorAll('nav a[aria-current="true"]')].map((a) =>
    a.getAttribute("href")
  );

async function visit(path: string) {
  route.path = path;
  await mount(<Sidebar />);
}

beforeEach(() => {
  route.path = "/invoices";
  stock.on = true;
  useUI.setState({ navOpen: {} });
});
afterEach(() => unmount());

describe("Masters navigation (plan 0015 B5)", () => {
  it("nests Accounts and Items, in the target order", async () => {
    await visit("/invoices");
    act(() => useUI.setState({ navOpen: { Accounts: true, Items: true } }));
    expect(entries("Masters")).toEqual([
      "Accounts",
      ["Group", "/masters/account-groups"],
      ["Ledger", "/masters/ledger"],
      "Items",
      ["Group", "/masters/stock-groups"],
      ["Stock Items", "/masters/stock"],
      ["Chart of accounts", "/masters/chart-of-accounts"],
      ["Parties", "/masters/parties"],
    ]);
    expect(entries("Books").map((e) => e[0])).not.toContain("Ledger");
  });

  it("starts collapsed away from its children", async () => {
    await visit("/invoices");
    expect([expanded("Accounts"), expanded("Items")]).toEqual([
      "false",
      "false",
    ]);
    expect(host.querySelector('a[href="/masters/ledger"]')).toBeNull();
  });

  it.each([
    ["/masters/ledger", "Accounts", "Items", "/masters/ledger"],
    ["/masters/stock/si-1", "Items", "Accounts", "/masters/stock"],
    ["/masters/stock-groups", "Items", "Accounts", "/masters/stock-groups"],
  ])("on %s opens %s and highlights the child", async (path, open, shut, href) => {
    await visit(path);
    expect([expanded(open), expanded(shut)]).toEqual(["true", "false"]);
    expect(current()).toEqual([href]);
  });

  it("hides Items while stock is off", async () => {
    stock.on = false;
    await visit("/invoices");
    expect(parent("Items")).toBeUndefined();
    expect(entries("Masters")[0]).toBe("Accounts");
  });

  it("toggles from a focusable native button and keeps the choice", async () => {
    await visit("/invoices");
    const toggle = parent("Accounts")!;
    // a native button, so Enter and Space click it
    expect([toggle.getAttribute("type"), toggle.tabIndex]).toEqual(["button", 0]);
    toggle.focus();
    expect(document.activeElement).toBe(toggle);
    await click(toggle);
    expect(expanded("Accounts")).toBe("true");
    await mount(<Sidebar />); // a remount in the same session
    expect(expanded("Accounts")).toBe("true");
    await click(parent("Accounts"));
    expect(expanded("Accounts")).toBe("false");
  });

  it("can be closed on a child route, and reopens on the next arrival", async () => {
    await visit("/masters/ledger");
    await click(parent("Accounts"));
    expect(expanded("Accounts")).toBe("false");
    await visit("/masters/account-groups");
    expect(expanded("Accounts")).toBe("true");
  });
});
