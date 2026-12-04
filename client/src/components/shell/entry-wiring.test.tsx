import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { useUI } from "@/lib/store/ui";
import { shortcutAction, useGlobalShortcuts } from "@/lib/use-shortcuts";

import { Sidebar } from "./sidebar";

const auth = vi.hoisted(() => ({ role: "accountant" as string | null }));
vi.mock("@/lib/auth/auth-context", () => ({
  useAuth: () => ({
    user: { name: "Asha Rao" },
    activeOrg: { id: "o1", name: "Org", role: null, companies: [] },
    activeCompany: { id: "c1", name: "Co", role: auth.role },
    isAdmin: false,
    logout: vi.fn(),
  }),
}));
const router = vi.hoisted(() => ({ push: vi.fn() }));
vi.mock("next/navigation", () => ({
  useRouter: () => router,
  usePathname: () => "/books/vouchers",
}));
vi.mock("@/lib/inbox-queries", () => ({
  useInboxDocuments: () => ({ data: [] }),
}));
const stock = vi.hoisted(() => ({ on: false as boolean | undefined }));
vi.mock("@/lib/stock-queries", () => ({ useStockEnabled: () => stock.on }));
vi.mock("@/components/shell/org-switcher", () => ({ OrgSwitcher: () => null }));
vi.mock("@/components/shell/company-switcher", () => ({
  CompanySwitcher: () => null,
}));

(
  globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }
).IS_REACT_ACT_ENVIRONMENT = true;

let root: Root;
let host: HTMLDivElement;
beforeEach(() => {
  auth.role = "accountant";
  stock.on = false;
  router.push.mockReset();
  useUI.setState({ quickVoucher: null, paletteOpen: false, navOpen: {} });
  host = document.createElement("div");
  document.body.appendChild(host);
  root = createRoot(host);
});
afterEach(() => {
  act(() => root.unmount());
  host.remove();
});

const key = (k: string, target: EventTarget | null = document.body) => ({
  key: k,
  metaKey: false,
  ctrlKey: false,
  altKey: false,
  target,
});

describe("shortcutAction", () => {
  it("routes F8/F9/F6/F5 to the Quick voucher and F7 to the page", () => {
    expect(shortcutAction(key("F8"), true)).toEqual({
      kind: "quick",
      type: "sales",
    });
    expect(shortcutAction(key("F9"), true)).toEqual({
      kind: "quick",
      type: "purchase",
    });
    expect(shortcutAction(key("F6"), true)).toEqual({
      kind: "quick",
      type: "receipt",
    });
    expect(shortcutAction(key("F5"), true)).toEqual({
      kind: "quick",
      type: "payment",
    });
    expect(shortcutAction(key("F7"), true)).toEqual({
      kind: "go",
      href: "/books/new-entry",
    });
  });

  it("is ignored while typing in a field, and without vouchers:write", () => {
    for (const tag of ["input", "textarea", "select"])
      expect(
        shortcutAction(key("F8", document.createElement(tag)), true)
      ).toBeNull();
    expect(shortcutAction(key("F8"), false)).toBeNull();
    expect(shortcutAction(key("F7"), false)).toBeNull();
    expect(shortcutAction({ ...key("F9"), ctrlKey: true }, true)).toBeNull();
  });
});

describe("useGlobalShortcuts", () => {
  function Probe() {
    useGlobalShortcuts();
    return null;
  }
  const press = (k: string, target: EventTarget = window) => {
    const e = new KeyboardEvent("keydown", {
      key: k,
      bubbles: true,
      cancelable: true,
    });
    act(() => {
      target.dispatchEvent(e);
    });
    return e;
  };

  it("F9 opens the Quick voucher on Purchase and prevents the browser default", () => {
    act(() => root.render(<Probe />));
    const e = press("F9");
    expect(e.defaultPrevented).toBe(true);
    expect(useUI.getState().quickVoucher?.type).toBe("purchase");
    press("F7");
    expect(router.push).toHaveBeenCalledWith("/books/new-entry");
  });

  it("does nothing from inside an input, or for an auditor", () => {
    act(() => root.render(<Probe />));
    const input = document.createElement("input");
    host.appendChild(input);
    expect(press("F5", input).defaultPrevented).toBe(false);
    expect(useUI.getState().quickVoucher).toBeNull();

    auth.role = "auditor";
    act(() => root.render(<Probe key="auditor" />));
    expect(press("F8").defaultPrevented).toBe(false);
    expect(useUI.getState().quickVoucher).toBeNull();
  });
});

describe("Sidebar role hiding", () => {
  const links = () =>
    [...host.querySelectorAll("nav a")].map((a) => a.textContent);
  const quick = () =>
    [...host.querySelectorAll("button")].find((b) =>
      b.textContent?.includes("Quick voucher")
    );

  it("a maker sees New entry after Vouchers and a working Quick voucher", () => {
    act(() => root.render(<Sidebar />));
    expect(links()).toEqual([
      "Document inbox",
      "Trial balance",
      "Day book",
      "Profit & Loss",
      "Balance sheet",
      "Vouchers",
      "New entry",
      "Chart of accounts",
      "Parties",
      "Settings",
    ]);
    expect(quick()!.disabled).toBe(false);
    act(() => quick()!.click());
    expect(useUI.getState().quickVoucher?.type).toBe("sales");
  });

  it("Items is offered only while stock is on", () => {
    const items = () =>
      [...host.querySelectorAll("nav button")].find(
        (b) => b.textContent === "Items"
      );
    stock.on = true;
    auth.role = "auditor";
    act(() => root.render(<Sidebar />));
    expect(items()).toBeDefined();
    stock.on = undefined; // company still loading → hidden
    act(() => root.render(<Sidebar key="loading" />));
    expect(items()).toBeUndefined();
  });

  it("an auditor sees neither New entry nor Quick voucher", () => {
    auth.role = "auditor";
    act(() => root.render(<Sidebar />));
    expect(links()).not.toContain("New entry");
    expect(quick()).toBeUndefined();
    // Settings is readable by every role (company:read)
    expect(links()).toContain("Settings");
  });

  it.each(["auditor", "data_entry_operator", "accountant", "org_admin"])(
    "%s sees Masters (read for every role) with the Accounts parent",
    (role) => {
      auth.role = role;
      act(() => root.render(<Sidebar />));
      const groups = [...host.querySelectorAll("nav > div > p")].map(
        (p) => p.textContent
      );
      expect(groups).toEqual(
        expect.arrayContaining(["Books", "Masters"])
      );
      // Masters sits between Books and Administration
      expect(groups.indexOf("Masters")).toBe(groups.indexOf("Books") + 1);
      act(() => useUI.setState({ navOpen: { Accounts: true } }));
      expect(links()).toEqual(
        expect.arrayContaining(["Ledger", "Chart of accounts", "Parties"])
      );
    }
  );
});
