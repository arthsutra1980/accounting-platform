import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import * as api from "@/lib/api";
import { ApiError } from "@/lib/api/errors";
import { FY_OPEN, K1_COMPANY } from "@/test/fixtures/company";
import {
  S1_KEYBOARD,
  S1_MONITOR,
  S1_STOCK,
  S1_WITH_NEGATIVE,
  S6_LOCKED,
  S6_OPENING,
} from "@/test/fixtures/stock";
import {
  $,
  button,
  choose,
  click,
  field,
  host,
  mount,
  submit,
  type,
  unmount,
} from "@/test/dom";

import { StockItemsView } from "./stock-items";

vi.mock("@/lib/api", async (original) => ({
  ...(await original<typeof import("@/lib/api")>()),
  getStockItems: vi.fn(),
  listStockGroups: vi.fn(),
  getStockMappings: vi.fn(),
  getCompany: vi.fn(),
  listFinancialYears: vi.fn(),
  createStockItem: vi.fn(),
  updateStockItem: vi.fn(),
  deleteStockItem: vi.fn(),
  getOpeningStock: vi.fn(),
  setOpeningStock: vi.fn(),
}));
const auth = vi.hoisted(() => ({ role: "finance_manager" as string | null }));
vi.mock("@/lib/auth/auth-context", () => ({
  useAuth: () => ({
    activeCompany: { id: "c1", name: "Sunrise Electronics", role: auth.role },
    activeOrg: null,
  }),
}));
vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn() }) }));
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

beforeEach(() => {
  vi.mocked(api.listStockGroups).mockReset().mockResolvedValue([]);
  vi.mocked(api.getStockMappings).mockReset().mockResolvedValue([]);
  auth.role = "finance_manager";
  vi.mocked(api.getStockItems).mockReset().mockResolvedValue(S1_WITH_NEGATIVE.stock);
  vi.mocked(api.getCompany).mockReset().mockResolvedValue(K1_COMPANY);
  vi.mocked(api.listFinancialYears).mockReset().mockResolvedValue([FY_OPEN]);
  vi.mocked(api.createStockItem).mockReset().mockResolvedValue(S1_KEYBOARD);
  vi.mocked(api.updateStockItem).mockReset().mockResolvedValue(S1_MONITOR);
  vi.mocked(api.deleteStockItem).mockReset().mockResolvedValue(undefined);
  vi.mocked(api.getOpeningStock).mockReset().mockResolvedValue(S6_OPENING.opening_stock);
  vi.mocked(api.setOpeningStock).mockReset().mockResolvedValue(S6_OPENING.opening_stock);
});
afterEach(() => unmount());

const dialog = () => host.querySelector<HTMLElement>('[role="dialog"]');
const dialogForm = () => dialog()!.querySelector("form");
const alertText = () => dialog()!.querySelector('[role="alert"]')?.textContent;

describe("Add / Edit / Delete item (FE3)", () => {
  it("adds an item with blanks left out", async () => {
    await mount(<StockItemsView />);
    await click(button("Add item"));
    await type("name", "  Wireless Keyboard ");
    await choose("unit", "PCS");
    await choose("gst_rate", "0.25");
    await submit(dialogForm());
    expect(api.createStockItem).toHaveBeenCalledWith({
      name: "Wireless Keyboard",
      unit: "PCS",
      gst_rate: "0.25",
    });
    expect(dialog()).toBeNull();
  });

  it("shows a 409 clash inline and stays open", async () => {
    vi.mocked(api.createStockItem).mockRejectedValue(
      new ApiError("x", 409, 'A stock item named "LED Monitor 24in" already exists')
    );
    await mount(<StockItemsView />);
    await click(button("Add item"));
    await type("name", "led monitor 24in");
    await submit(dialogForm());
    expect(alertText()).toBe('A stock item named "LED Monitor 24in" already exists');
    expect(dialog()).not.toBeNull();
  });

  it("checks the form before calling (HSN length)", async () => {
    await mount(<StockItemsView />);
    await click(button("Add item"));
    await type("name", "Pen");
    await type("hsn_sac", "12345");
    await submit(dialogForm());
    expect(alertText()).toBe("HSN/SAC is 4, 6 or 8 digits.");
    expect(api.createStockItem).not.toHaveBeenCalled();
  });

  it("an unchanged edit makes no call; a change sends only that key", async () => {
    await mount(<StockItemsView />);
    await click($('[aria-label="Edit LED Monitor 24in"]'));
    expect(field<HTMLSelectElement>("unit").disabled).toBe(true);
    expect(dialog()!.textContent).toContain("The unit can't change after the item is used.");
    await submit(dialogForm());
    expect(api.updateStockItem).not.toHaveBeenCalled();
    expect(dialog()).toBeNull();

    await click($('[aria-label="Edit LED Monitor 24in"]'));
    await type("reorder_level", "8");
    await submit(dialogForm());
    expect(api.updateStockItem).toHaveBeenCalledWith("si-monitor", { reorder_level: "8" });
  });

  it("shows a 422 from the server inline on edit", async () => {
    vi.mocked(api.updateStockItem).mockRejectedValue(
      new ApiError("x", 422, "HSN/SAC must be 4, 6 or 8 digits")
    );
    await mount(<StockItemsView />);
    await click($('[aria-label="Edit Wireless Keyboard"]'));
    expect(field<HTMLSelectElement>("unit").disabled).toBe(false);
    await type("name", "Wireless Keyboard Pro");
    await submit(dialogForm());
    expect(alertText()).toBe("HSN/SAC must be 4, 6 or 8 digits");
  });

  it("offers Delete only while the server says can_delete", async () => {
    await mount(<StockItemsView />);
    expect($('[aria-label="Delete LED Monitor 24in"]')).toBeNull();
    await click($('[aria-label="Delete Wireless Keyboard"]'));
    await submit(dialogForm());
    expect(api.deleteStockItem).toHaveBeenCalledWith("si-kbd");
  });

  it("refuses a delete inline (409 used)", async () => {
    vi.mocked(api.deleteStockItem).mockRejectedValue(
      new ApiError("x", 409, '"Wireless Keyboard" is used in vouchers')
    );
    await mount(<StockItemsView />);
    await click($('[aria-label="Delete Wireless Keyboard"]'));
    await submit(dialogForm());
    expect(alertText()).toBe('"Wireless Keyboard" is used in vouchers');
  });
});

describe("Opening stock editor (FE3)", () => {
  it("starts from the server's lines, shows the derived rate, sends the full set", async () => {
    vi.mocked(api.getStockItems).mockResolvedValue(S1_STOCK.stock);
    await mount(<StockItemsView />);
    await click(button("Opening stock"));
    expect(field<HTMLSelectElement>("item-0").value).toBe("si-monitor");
    expect(field<HTMLInputElement>("qty-0").value).toBe("10.000");
    expect(dialog()!.querySelector("[data-rate]")!.textContent).toBe("₹9,000.0000");
    expect(dialog()!.textContent).toContain("Saved total ₹90,000.00");

    // unchanged → no call
    await submit(dialogForm());
    expect(api.setOpeningStock).not.toHaveBeenCalled();

    await click(button("Opening stock"));
    await type("value-0", "95000");
    expect(dialog()!.querySelector("[data-rate]")!.textContent).toBe("₹9,500.0000");
    await submit(dialogForm());
    expect(api.setOpeningStock).toHaveBeenCalledWith({
      lines: [{ stock_item_id: "si-monitor", qty: "10.000", value: "95000" }],
    });
  });

  it("removing every row sends [] (removes all)", async () => {
    await mount(<StockItemsView />);
    await click(button("Opening stock"));
    await click(dialog()!.querySelector<HTMLElement>('[aria-label="Remove row"]'));
    await submit(dialogForm());
    expect(api.setOpeningStock).toHaveBeenCalledWith({ lines: [] });
  });

  it("refuses duplicates client-side and shows the server's 409", async () => {
    await mount(<StockItemsView />);
    await click(button("Opening stock"));
    await click(button("Add row", dialog()!));
    await choose("item-1", "si-monitor");
    await type("qty-1", "1");
    await type("value-1", "1");
    await submit(dialogForm());
    expect(alertText()).toBe("Each item can appear only once.");

    vi.mocked(api.setOpeningStock).mockRejectedValue(
      new ApiError("x", 409, "FY 2026-27 is closed; its opening balances are fixed.")
    );
    await choose("item-1", "si-kbd");
    await submit(dialogForm());
    expect(alertText()).toBe("FY 2026-27 is closed; its opening balances are fixed.");
  });

  it("is disabled with the server's reason when not editable", async () => {
    vi.mocked(api.getOpeningStock).mockResolvedValue(S6_LOCKED);
    await mount(<StockItemsView />);
    await click(button("Opening stock"));
    expect(dialog()!.textContent).toContain(S6_LOCKED.reason_not_editable);
    expect(field<HTMLInputElement>("qty-0").disabled).toBe(true);
    expect(button("Save opening stock", dialog()!)!.disabled).toBe(true);
  });

  it("is read-only without periods:manage", async () => {
    auth.role = "accountant";
    await mount(<StockItemsView />);
    await click(button("Opening stock"));
    expect(dialog()!.textContent).toContain("Your role can view opening stock");
    expect(button("Save opening stock", dialog()!)!.disabled).toBe(true);
  });
});
