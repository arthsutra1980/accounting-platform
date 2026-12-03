import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import * as api from "@/lib/api";
import { ApiError } from "@/lib/api/errors";
import type { DocumentInvoice, LineStock } from "@/lib/api/types";
import { S1_KEYBOARD, S1_MONITOR, S1_STOCK } from "@/test/fixtures/stock";
import {
  lineStockOf,
  NEEDS_ITEM,
  stockInvoice,
  T1_STOCK,
  T5_ROW,
} from "@/test/fixtures/stock-inbox";
import { $, button, choose, click, field, host, mount, type, unmount } from "@/test/dom";

import { ExtractedFields } from "./reading-panel";

vi.mock("@/lib/api", async (original) => ({
  ...(await original<typeof import("@/lib/api")>()),
  getStockItems: vi.fn(),
  putStockMapping: vi.fn(),
  deleteStockMapping: vi.fn(),
  createItemFromLine: vi.fn(),
}));
vi.mock("@/lib/auth/auth-context", () => ({
  useAuth: () => ({
    activeCompany: { id: "c1", name: "Sunrise", role: "data_entry_operator" },
    activeOrg: null,
  }),
}));

beforeEach(() => {
  vi.mocked(api.getStockItems).mockReset().mockResolvedValue({
    ...S1_STOCK.stock,
    items: [S1_MONITOR, S1_KEYBOARD],
  });
  vi.mocked(api.putStockMapping)
    .mockReset()
    .mockResolvedValue({ mapping: T5_ROW, replaced: null });
  vi.mocked(api.deleteStockMapping).mockReset().mockResolvedValue(undefined);
  vi.mocked(api.createItemFromLine)
    .mockReset()
    .mockResolvedValue({ item: S1_KEYBOARD, mapping: T5_ROW });
});
afterEach(() => unmount());

const show = (stock: LineStock | null, over: Partial<DocumentInvoice> = {}) =>
  mount(<ExtractedFields invoices={[stockInvoice(stock, over)]} documentId="d1" />);
const chip = () => $("[data-stock-status]");

describe("chip per status (server data only)", () => {
  it.each([
    [lineStockOf({ via: "mapping_party" }), "matched", "Matched · via party mapping"],
    [lineStockOf({ via: "mapping" }), "matched", "Matched · via mapping"],
    [lineStockOf({ via: "name" }), "matched", "Matched · via name"],
    [lineStockOf({ status: "not_stock", via: "sac", stock_item_id: null, stock_item_name: null }), "not_stock", "Not stock · via SAC"],
    [lineStockOf({ status: "not_stock", via: "mapping", stock_item_id: null, stock_item_name: null }), "not_stock", "Not stock · via mapping"],
    [NEEDS_ITEM, "needs_item", "Needs item"],
    [lineStockOf({ status: "needs_unit", message: "Invoice says KGS; the item is in NOS — fix the unit on the line or choose another item" }), "needs_unit", "Needs unit · via mapping"],
    [lineStockOf({ status: "needs_qty", message: "Enter the line amount" }), "needs_qty", "Needs qty · via mapping"],
  ])("%#", async (stock, status, text) => {
    await show(stock);
    expect(chip()?.getAttribute("data-stock-status")).toBe(status);
    expect(chip()?.textContent).toBe(text);
  });

  it("shows the item and the server message as plain text", async () => {
    await show(lineStockOf({ status: "needs_unit", message: "<b>Invoice says KGS</b>" }));
    expect(host.textContent).toContain("→ MS Angle 40x40 (KGS)");
    expect($("[data-stock-message]")?.textContent).toBe("<b>Invoice says KGS</b>");
    expect($("[data-stock-message] b")).toBeNull();
  });

  it("shows no chip without stock info, or when stock is off", async () => {
    await show(null);
    expect(chip()).toBeNull();
    await show(lineStockOf({ via: "disabled", status: "not_stock" }));
    expect(chip()).toBeNull();
  });
});

describe("gating by the server flags", () => {
  it("no flags → no action buttons", async () => {
    await show(lineStockOf({ can_add_mapping: false, can_change_mapping: false }));
    expect($("[data-stock-actions]")).toBeNull();
  });
  it("can_add only: choose / create / not stock, no Forget", async () => {
    await show(NEEDS_ITEM);
    expect(button("Choose item")).toBeTruthy();
    expect(button("Create item")).toBeTruthy();
    expect(button("Not a stock item")).toBeTruthy();
    expect(button("Forget mapping")).toBeUndefined();
  });
  it("can_change: Change + Forget on a mapped line; no Create item", async () => {
    await show(T1_STOCK);
    expect(button("Change")).toBeTruthy();
    expect(button("Forget mapping")).toBeTruthy();
    expect(button("Create item")).toBeUndefined();
  });
  it("no Forget on a name match (no mapping to forget)", async () => {
    await show(lineStockOf({ via: "name", mapping_id: null }));
    expect(button("Forget mapping")).toBeUndefined();
  });
});

describe("invoice header notes", () => {
  it("counts lines needing attention and shows the live-draft note", async () => {
    await show(NEEDS_ITEM, { has_live_draft: true });
    expect($("[data-stock-attention]")?.textContent).toBe("1 line needs attention");
    expect($("[data-stock-draft-note]")?.textContent).toBe(
      "Mapping changes apply to new drafts — delete the draft and bridge again"
    );
  });
  it("nothing when all lines are fine and there is no live draft", async () => {
    await show(T1_STOCK);
    expect($("[data-stock-notes]")).toBeNull();
  });
});

describe("actions send the right T3 / T4 / T6 bodies", () => {
  it("Choose item → searchable picker → T3 company-wide", async () => {
    await show(NEEDS_ITEM);
    await click(button("Choose item"));
    expect(host.textContent).toContain("LED Monitor 24in");
    expect(host.textContent).toContain("HSN 8528");
    await type("item_search", "keyb");
    expect($("[data-pick]")?.getAttribute("data-pick")).toBe(S1_KEYBOARD.id);
    expect(host.querySelectorAll("[data-pick]")).toHaveLength(1);
    await click($("[data-pick]"));
    expect(api.putStockMapping).toHaveBeenCalledWith({
      description: "MS ANGLE 40 X 40",
      stock_item_id: S1_KEYBOARD.id,
      party_id: null,
      document_id: "d1",
    });
  });

  it("'Only for <party>' scopes T3 to the invoice's party", async () => {
    await show(NEEDS_ITEM);
    expect(host.textContent).toContain("Only for Acme Traders");
    await click(field("only_for_party"));
    await click(button("Not a stock item"));
    expect(api.putStockMapping).toHaveBeenCalledWith({
      description: "MS ANGLE 40 X 40",
      stock_item_id: null,
      party_id: "p-acme",
      document_id: "d1",
    });
  });

  it("the checkbox is disabled when the invoice has no party id", async () => {
    await show(NEEDS_ITEM, { party_id: null });
    expect(field<HTMLInputElement>("only_for_party").disabled).toBe(true);
    await click(button("Not a stock item"));
    expect(vi.mocked(api.putStockMapping).mock.calls[0][0].party_id).toBeNull();
  });

  it("Forget mapping asks first, then → T4 with the mapping id", async () => {
    await show(T1_STOCK);
    await click(button("Forget mapping"));
    expect(api.deleteStockMapping).not.toHaveBeenCalled();
    expect($("[data-forget-confirm]")).not.toBeNull();
    await click(button("Yes, forget"));
    expect(api.deleteStockMapping).toHaveBeenCalledWith("map-1");
  });

  it("Create item → prefilled dialog → T6 with the key as shown", async () => {
    await show(NEEDS_ITEM);
    await click(button("Create item"));
    const dlg = host.querySelector('[role="dialog"]')!;
    expect(field<HTMLInputElement>("name").value).toBe("MS ANGLE 40 X 40");
    expect(field<HTMLSelectElement>("unit").value).toBe("NOS");
    expect(field<HTMLSelectElement>("gst_rate").value).toBe("18");
    expect(field<HTMLInputElement>("hsn_sac").value).toBe("7214");
    await choose("unit", "KGS");
    await click(button("Create item", dlg));
    expect(api.createItemFromLine).toHaveBeenCalledWith("d1", 0, 0, {
      description_key: "ms angle 40x40",
      party_scoped: false,
      name: "MS ANGLE 40 X 40",
      unit: "KGS",
      gst_rate: "18",
      hsn_sac: "7214",
    });
    expect(host.querySelector('[role="dialog"]')).toBeNull();
  });

  it("T6 needs a GST rate when the line's is not allowed (no call)", async () => {
    const inv = stockInvoice(NEEDS_ITEM);
    inv.items[0] = { ...inv.items[0], gst_rate: 7 };
    await mount(<ExtractedFields invoices={[inv]} documentId="d1" />);
    await click(button("Create item"));
    await click(button("Create item", host.querySelector('[role="dialog"]')!));
    expect(api.createItemFromLine).not.toHaveBeenCalled();
    expect(host.querySelector('[role="dialog"] [role="alert"]')?.textContent).toBe(
      "Choose a GST rate for this item"
    );
  });
});

describe("refusals show inline", () => {
  it("T3 403 shows the server's text and keeps the line", async () => {
    vi.mocked(api.putStockMapping).mockRejectedValue(
      new ApiError("x", 403, "Only an accountant can change an existing mapping")
    );
    await show(NEEDS_ITEM);
    await click(button("Not a stock item"));
    expect($('[data-stock-actions] [role="alert"]')?.textContent).toBe(
      "Only an accountant can change an existing mapping"
    );
  });
  it("T6 409 shows inside the dialog and it stays open", async () => {
    vi.mocked(api.createItemFromLine).mockRejectedValue(
      new ApiError("x", 409, 'A stock item named "MS ANGLE 40 X 40" already exists')
    );
    await show(NEEDS_ITEM);
    await click(button("Create item"));
    await click(button("Create item", host.querySelector('[role="dialog"]')!));
    expect(host.querySelector('[role="dialog"] [role="alert"]')?.textContent).toContain(
      "already exists"
    );
  });
  it("T4 404 is shown", async () => {
    vi.mocked(api.deleteStockMapping).mockRejectedValue(new ApiError("x", 404, "Mapping not found"));
    await show(T1_STOCK);
    await click(button("Forget mapping"));
    await click(button("Yes, forget"));
    expect($('[data-stock-actions] [role="alert"]')?.textContent).toBe("Mapping not found");
  });
});
