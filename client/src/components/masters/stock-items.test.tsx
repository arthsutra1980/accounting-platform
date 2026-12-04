import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import * as api from "@/lib/api";
import { ApiError } from "@/lib/api/errors";
import { shortcutAction } from "@/lib/use-shortcuts";
import { trailFor } from "@/components/shell/topbar";
import { FY_OPEN, K1_COMPANY } from "@/test/fixtures/company";
import {
  S1_EMPTY,
  S1_STOCK,
  S1_WITH_NEGATIVE,
} from "@/test/fixtures/stock";
import { $, button, click, host, mount, type, unmount } from "@/test/dom";

import { StockItemsView } from "./stock-items";

vi.mock("@/lib/api", async (original) => ({
  ...(await original<typeof import("@/lib/api")>()),
  getStockItems: vi.fn(),
  listStockGroups: vi.fn(),
  getStockMappings: vi.fn(),
  getCompany: vi.fn(),
  listFinancialYears: vi.fn(),
}));
const auth = vi.hoisted(() => ({ role: "accountant" as string | null }));
vi.mock("@/lib/auth/auth-context", () => ({
  useAuth: () => ({
    activeCompany: { id: "c1", name: "Sunrise Electronics", role: auth.role },
    activeOrg: null,
  }),
}));
vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn() }) }));
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

const company = (stock_enabled: boolean) => ({
  ...K1_COMPANY,
  company: { ...K1_COMPANY.company, stock_enabled },
});

beforeEach(() => {
  vi.mocked(api.listStockGroups).mockReset().mockResolvedValue([]);
  vi.mocked(api.getStockMappings).mockReset().mockResolvedValue([]);
  auth.role = "accountant";
  vi.mocked(api.getStockItems).mockReset().mockResolvedValue(S1_STOCK.stock);
  vi.mocked(api.getCompany).mockReset().mockResolvedValue(company(true));
  vi.mocked(api.listFinancialYears).mockReset().mockResolvedValue([FY_OPEN]);
});
afterEach(() => unmount());

const cells = () =>
  [...host.querySelectorAll('table[aria-label="Stock items"] tbody tr')].map((r) =>
    [...r.querySelectorAll("td")].slice(0, 13).map((c) => c.textContent)
  );
const totals = () =>
  [...host.querySelectorAll('table[aria-label="Stock items"] tfoot td')].map(
    (c) => c.textContent
  );

describe("Stock items page (FE2)", () => {
  it("renders the S1 fixture exactly", async () => {
    await mount(<StockItemsView />);
    expect(cells()).toEqual([
      [
        "LED Monitor 24in18%",
        "—",
        "8528",
        "NOS",
        "10",
        "₹90,000.00",
        "20",
        "₹1,90,000.00",
        "18",
        "12",
        "₹9,333.3333",
        "₹1,12,000.00",
        "OK",
      ],
    ]);
    expect(totals()).toEqual([
      "Total",
      "₹90,000.00",
      "",
      "₹1,90,000.00",
      "",
      "₹1,12,000.00",
      "",
    ]);
    expect(host.querySelector('[role="status"]')).toBeNull();
    expect(api.getStockItems).toHaveBeenCalledWith({ fyId: null, asOf: null });
    expect(
      host.querySelector<HTMLAnchorElement>('a[aria-label="Movements of LED Monitor 24in"]')!
        .getAttribute("href")
    ).toBe("/masters/stock/si-monitor?fy=fy-1");
  });

  it("explains the selected row with the server's numbers", async () => {
    await mount(<StockItemsView />);
    const text = host.textContent!;
    expect(text).toContain("How the LED Monitor 24in figure is worked out");
    expect(text).toContain("Opening 10 NOS worth ₹90,000.00");
    expect(text).toContain("₹9,333.3333 per NOS");
    expect(text).toContain("Closing value ₹1,12,000.00");
  });

  it("banners and pills negative and low items", async () => {
    vi.mocked(api.getStockItems).mockResolvedValue(S1_WITH_NEGATIVE.stock);
    await mount(<StockItemsView />);
    expect($('[role="status"]')!.textContent).toBe(
      "1 item is below zero — its closing value counts as ₹0."
    );
    expect(cells().map((r) => [r[0], r[9], r[10], r[11], r[12]])).toEqual([
      ["Gel Pen Box18%", "-3", "₹9,333.3333", "₹0.00", "Below zero"],
      ["LED Monitor 24in18%", "12", "₹9,333.3333", "₹1,12,000.00", "OK"],
      ["Wireless Keyboard0.25%", "0", "—", "₹0.00", "Reorder < 50"],
    ]);
    await click(host.querySelector<HTMLElement>('tr[data-item="si-neg"]'));
    expect(host.textContent).toContain("below zero, so its closing value counts as ₹0");
  });

  it("filters rows by name or HSN", async () => {
    vi.mocked(api.getStockItems).mockResolvedValue(S1_WITH_NEGATIVE.stock);
    await mount(<StockItemsView />);
    await type(host.querySelector<HTMLInputElement>('input[name="search"]')!, "9608");
    expect(cells().map((r) => r[0])).toEqual(["Gel Pen Box18%"]);
  });

  it("asks the server for an as-at date and shows its refusal", async () => {
    await mount(<StockItemsView />);
    vi.mocked(api.getStockItems).mockRejectedValue(
      new ApiError("x", 422, "as_of must lie in FY 2026-27")
    );
    await type(host.querySelector<HTMLInputElement>('input[name="as_of"]')!, "2028-01-01");
    expect(api.getStockItems).toHaveBeenLastCalledWith({ fyId: null, asOf: "2028-01-01" });
    expect($('[role="alert"]')!.textContent).toBe("as_of must lie in FY 2026-27");
  });

  it("empty state offers Add item to writers", async () => {
    vi.mocked(api.getStockItems).mockResolvedValue(S1_EMPTY.stock);
    await mount(<StockItemsView />);
    expect(host.textContent).toContain("No stock items yet");
    expect(button("Add item")).toBeTruthy();
  });

  it("a clerk (stock:write) can add but not edit", async () => {
    auth.role = "data_entry_operator";
    await mount(<StockItemsView />);
    expect(button("Add item")).toBeDefined();
    expect(host.querySelector('[aria-label^="Edit "]')).toBeNull();
    expect(host.textContent).not.toContain("Read-only");
    expect(host.textContent).toContain("needs a Masters role");
  });

  it("is read-only without stock:write", async () => {
    auth.role = "auditor";
    await mount(<StockItemsView />);
    expect(button("Add item")).toBeUndefined();
    expect(host.querySelector('[aria-label^="Edit "]')).toBeNull();
    expect(host.textContent).toContain("Read-only");
  });

  it("shows a turned-off panel and asks nothing when stock is off", async () => {
    vi.mocked(api.getCompany).mockResolvedValue(company(false));
    await mount(<StockItemsView />);
    expect(host.textContent).toContain("Stock is turned off for this company");
    expect(api.getStockItems).not.toHaveBeenCalled();
  });
});

describe("Stock shell wiring (FE2)", () => {
  const key = { key: "^", code: "Digit6", shiftKey: true, metaKey: false, ctrlKey: false, altKey: false, target: document.body };
  it("Shift+6 opens Stock items only when stock is on", () => {
    expect(shortcutAction(key, false, true)).toEqual({ kind: "go", href: "/masters/stock" });
    expect(shortcutAction(key, false, false)).toBeNull();
    expect(shortcutAction({ ...key, target: document.createElement("input") }, true, true)).toBeNull();
  });
  it("breadcrumbs", () => {
    expect(trailFor("/masters/stock")).toEqual({ group: "Masters", crumbs: [{ label: "Stock items" }] });
    expect(trailFor("/masters/stock/si-1").crumbs[0]).toEqual({ label: "Stock items", href: "/masters/stock" });
  });
});
