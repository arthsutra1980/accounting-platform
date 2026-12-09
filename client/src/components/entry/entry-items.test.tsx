import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import * as api from "@/lib/api";
import { PREVIEW_DEBOUNCE_MS } from "@/lib/books-queries";
import { ENTRY_LEDGERS, FY, SALES_PREVIEW } from "@/test/fixtures/entry";
import {
  S1_STOCK,
  S5_ITEM_A,
  S5_ITEM_B,
  S5_PREVIEW,
  S5_PREVIEW_INTER,
} from "@/test/fixtures/stock";

import { EntryBuilder } from "./entry-builder";

vi.mock("@/lib/api", async (original) => ({
  ...(await original<typeof import("@/lib/api")>()),
  listFinancialYears: vi.fn(),
  listLedgers: vi.fn(),
  previewEntry: vi.fn(),
  getStockItems: vi.fn(),
  listStockGroups: vi.fn(),
  createStockItem: vi.fn(),
  createEntry: vi.fn(),
}));
const auth = vi.hoisted(() => ({ role: "accountant" as string | null }));
vi.mock("@/lib/auth/auth-context", () => ({
  useAuth: () => ({
    activeCompany: { id: "c1", name: "Co", role: auth.role },
    activeOrg: null,
  }),
}));
vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn() }) }));
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

let root: Root;
let host: HTMLDivElement;
const flush = (ms = 50) =>
  act(async () => {
    await vi.advanceTimersByTimeAsync(ms);
  });
async function settle() {
  await flush(PREVIEW_DEBOUNCE_MS + 50);
  await flush();
}
async function mount(props: { allowItems?: boolean; compact?: boolean } = { allowItems: true }) {
  act(() => root.unmount());
  root = createRoot(host);
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  act(() =>
    root.render(
      <QueryClientProvider client={qc}>
        <EntryBuilder initialType="sales" {...props} />
      </QueryClientProvider>
    )
  );
  await flush();
}
const field = <T extends HTMLElement>(name: string) => host.querySelector<T>(`[name="${name}"]`)!;
function setVal(el: HTMLInputElement | HTMLSelectElement, v: string, ev: string) {
  act(() => {
    Object.getOwnPropertyDescriptor(Object.getPrototypeOf(el), "value")!.set!.call(el, v);
    el.dispatchEvent(new Event(ev, { bubbles: true }));
  });
}
const choose = (n: string, v: string) => setVal(field<HTMLSelectElement>(n), v, "change");
const type = (n: string, v: string) => setVal(field<HTMLInputElement>(n), v, "input");
const click = async (el: Element | null | undefined) => {
  act(() => (el as HTMLElement).click());
  await flush();
};
const modeButton = (m: string) => host.querySelector(`[data-mode="${m}"]`);

beforeEach(() => {
  vi.mocked(api.listStockGroups).mockReset().mockResolvedValue([]);
  vi.useFakeTimers();
  vi.setSystemTime(new Date("2026-12-01T10:00:00"));
  auth.role = "accountant";
  vi.mocked(api.listFinancialYears).mockReset().mockResolvedValue([FY]);
  vi.mocked(api.listLedgers).mockReset().mockResolvedValue(ENTRY_LEDGERS);
  vi.mocked(api.previewEntry).mockReset().mockResolvedValue(S5_PREVIEW);
  vi.mocked(api.getStockItems)
    .mockReset()
    .mockResolvedValue({ ...S1_STOCK.stock, items: [S5_ITEM_A, S5_ITEM_B] });
  vi.mocked(api.createStockItem).mockReset();
  host = document.createElement("div");
  document.body.appendChild(host);
  root = createRoot(host);
});
afterEach(() => {
  act(() => root.unmount());
  host.remove();
  vi.useRealTimers();
});

async function fillS5() {
  await click(modeButton("items"));
  choose("party", "l-acme");
  choose("placeOfSupply", "intra");
  choose("item-0", "si-a");
  type("qty-0", "2");
  type("rate-0", "500.00");
  await click([...host.querySelectorAll("button")].find((b) => b.textContent?.includes("Add line")));
  choose("item-1", "si-b");
  type("qty-1", "3");
  type("rate-1", "333.33");
  await settle();
}

const tableRows = (label: string, part = "tbody") =>
  [...host.querySelectorAll(`table[aria-label="${label}"] ${part} tr`)].map((tr) =>
    [...tr.querySelectorAll("td")].map((td) => td.textContent)
  );
const lineRows = () =>
  [...host.querySelectorAll("table:not([aria-label]) tbody tr")].map((tr) =>
    [...tr.querySelectorAll("td")].map((td) => td.textContent)
  );

describe("New entry — With items (FE5)", () => {
  it("sends S5 items (GST defaulted from each item) and renders the S5 fixture exactly", async () => {
    auth.role = "finance_manager"; // may post
    await mount();
    await fillS5();
    expect(api.previewEntry).toHaveBeenLastCalledWith({
      type: "sales",
      fy_id: "fy-1",
      date: "2026-12-01",
      party_ledger_id: "l-acme",
      place_of_supply: "intra",
      items: [
        { stock_item_id: "si-a", qty: "2", rate: "500.00", gst_rate: "18" },
        { stock_item_id: "si-b", qty: "3", rate: "333.33", gst_rate: "5" },
      ],
    });
    expect(tableRows("Preview items")).toEqual([
      ["Item A", "2 NOS", "₹500.0000", "₹1,000.00", "18%", "₹90.00 + ₹90.00"],
      ["Item B", "3 NOS", "₹333.3300", "₹999.99", "5%", "₹25.00 + ₹25.00"],
    ]);
    expect(lineRows()).toEqual([
      ["Acme Traders", "₹2,230.00", "—"],
      ["Sales GST 5%", "—", "₹999.99"],
      ["Sales GST 18%", "—", "₹1,000.00"],
      ["Output CGST", "—", "₹115.00"],
      ["Output SGST", "—", "₹115.00"],
      ["Round Off", "—", "₹0.01"],
    ]);
    // stock_checks: the warn row as an amber note, never blocking
    const warns = host.querySelectorAll('[data-stock-check="warn"]');
    expect(warns).toHaveLength(1);
    expect(warns[0].textContent).toContain("Item B would be 2 NOS below zero after this sale.");
    expect(host.querySelector('[data-stock-check="ok"]')).toBeNull();
    const post = [...host.querySelectorAll("button")].find((b) => b.textContent?.includes("Save & post"));
    expect(post?.disabled).toBe(false);
  });

  it("renders the inter-state variant's IGST per line", async () => {
    vi.mocked(api.previewEntry).mockResolvedValue(S5_PREVIEW_INTER);
    await mount();
    await fillS5();
    expect(tableRows("Preview items").map((r) => r[5])).toEqual(["₹180.00", "₹50.00"]);
  });

  it("sends nothing while a row is incomplete; a GST override is sent", async () => {
    await mount();
    await click(modeButton("items"));
    choose("party", "l-acme");
    choose("item-0", "si-a");
    type("qty-0", "2");
    await settle();
    expect(api.previewEntry).not.toHaveBeenCalled();
    type("rate-0", "500");
    choose("gst-0", "12");
    await settle();
    expect(vi.mocked(api.previewEntry).mock.lastCall![0].items).toEqual([
      { stock_item_id: "si-a", qty: "2", rate: "500", gst_rate: "12" },
    ]);
  });

  it("E-C3: a line's Cess % is optional (hint = the item's), sent only when typed, and checked", async () => {
    vi.mocked(api.getStockItems).mockResolvedValue({
      ...S1_STOCK.stock,
      items: [{ ...S5_ITEM_A, cess_rate: "12.0000" }, S5_ITEM_B],
    });
    await mount();
    await click(modeButton("items"));
    choose("party", "l-acme");
    choose("item-0", "si-a");
    type("qty-0", "2");
    type("rate-0", "500");
    await settle();
    expect(field<HTMLInputElement>("cess-0")!.placeholder).toBe("12");
    expect(vi.mocked(api.previewEntry).mock.lastCall![0].items![0]).not.toHaveProperty("cess_rate");
    vi.mocked(api.previewEntry).mockClear();
    type("cess-0", "450");
    await settle();
    expect(api.previewEntry).not.toHaveBeenCalled();
    expect(host.textContent).toContain("Cess is a % from 0 to 400");
    type("cess-0", "15");
    await settle();
    expect(vi.mocked(api.previewEntry).mock.lastCall![0].items![0]).toMatchObject({ cess_rate: "15" });
  });

  it("switching mode clears the other mode's fields", async () => {
    vi.mocked(api.previewEntry).mockResolvedValue(SALES_PREVIEW);
    await mount();
    choose("party", "l-acme");
    type("taxableValue", "10000");
    await click(modeButton("items"));
    expect(field("taxableValue")).toBeNull();
    choose("item-0", "si-a");
    await click(modeButton("amount"));
    expect(field<HTMLInputElement>("taxableValue").value).toBe("");
    await click(modeButton("items"));
    expect(field<HTMLSelectElement>("item-0").value).toBe("");
    type("qty-0", "1");
    type("rate-0", "1");
    choose("item-0", "si-a");
    await settle();
    const sent = vi.mocked(api.previewEntry).mock.lastCall![0];
    expect(sent.taxable_value).toBeUndefined();
    expect(sent.gst_rate).toBeUndefined();
  });

  it("＋ New item opens Add item and selects the created item", async () => {
    vi.mocked(api.createStockItem).mockResolvedValue({ ...S5_ITEM_A, id: "si-new", name: "Cable", gst_rate: "12" });
    await mount();
    await click(modeButton("items"));
    await click(host.querySelector('[data-new-item="0"]'));
    const dialog = host.querySelector('[role="dialog"]')!;
    setVal(dialog.querySelector<HTMLInputElement>('[name="name"]')!, "Cable", "input");
    act(() => {
      dialog.querySelector("form")!.dispatchEvent(new Event("submit", { bubbles: true, cancelable: true }));
    });
    await flush();
    expect(api.createStockItem).toHaveBeenCalledWith({ name: "Cable", unit: "NOS", gst_rate: "18" });
    expect(host.querySelector('[role="dialog"]')).toBeNull();
    expect(field<HTMLSelectElement>("item-0").value).toBe("si-new");
    expect(field<HTMLSelectElement>("gst-0").value).toBe("12");
  });

  it("shows ＋ New item to a clerk (stock:write)", async () => {
    auth.role = "data_entry_operator";
    await mount();
    await click(modeButton("items"));
    expect(host.querySelector('[data-new-item="0"]')).not.toBeNull();
  });

  it("hides ＋ New item without stock:write", async () => {
    auth.role = "auditor";
    await mount();
    await click(modeButton("items"));
    expect(host.querySelector('[data-new-item="0"]')).toBeNull();
  });

  it("no mode toggle without allowItems (stock off) or in the Quick voucher", async () => {
    await mount({ allowItems: false });
    expect(modeButton("items")).toBeNull();
    await mount({ compact: true });
    expect(modeButton("items")).toBeNull();
    expect(api.getStockItems).not.toHaveBeenCalled();
  });

  it("receipt/payment never show the toggle", async () => {
    await mount();
    await click(host.querySelector('[data-entry-type="receipt"]'));
    expect(modeButton("items")).toBeNull();
  });
});
