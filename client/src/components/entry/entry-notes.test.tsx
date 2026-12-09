import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import * as api from "@/lib/api";
import { ApiError } from "@/lib/api/errors";
import type {
  EntryPreview,
  NoteBalance,
  Voucher,
  VoucherType,
} from "@/lib/api/types";
import { PREVIEW_DEBOUNCE_MS } from "@/lib/books-queries";
import {
  ENTRY_DRAFT,
  ENTRY_LEDGERS,
  FY,
  SALES_PREVIEW,
} from "@/test/fixtures/entry";
import { S1_STOCK, S5_ITEM_A, S5_ITEM_B } from "@/test/fixtures/stock";

import { EntryBuilder } from "./entry-builder";

vi.mock("@/lib/api", async (original) => ({
  ...(await original<typeof import("@/lib/api")>()),
  listFinancialYears: vi.fn(),
  listLedgers: vi.fn(),
  listVouchers: vi.fn(),
  listVoucherTypes: vi.fn(),
  getVoucher: vi.fn(),
  previewEntry: vi.fn(),
  createEntry: vi.fn(),
  postVoucher: vi.fn(),
  getStockItems: vi.fn(),
  listStockGroups: vi.fn(),
}));
vi.mock("@/lib/auth/auth-context", () => ({
  useAuth: () => ({
    activeCompany: { id: "c1", name: "Co", role: "finance_manager" },
    activeOrg: null,
  }),
}));
const router = vi.hoisted(() => ({ push: vi.fn() }));
vi.mock("next/navigation", () => ({ useRouter: () => router }));
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

(
  globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }
).IS_REACT_ACT_ENVIRONMENT = true;

const TYPES = [
  { id: "vt-sales", code: "SALES", name: "Sales" },
  { id: "vt-purchase", code: "PURCHASE", name: "Purchase" },
] as VoucherType[];

const BALANCE: NoteBalance = {
  by_rate: [
    { gst_rate: "18", taxable: "3000.00", igst: "0.00", cgst: "270.00", sgst: "270.00" },
  ],
  items: [{ stock_item_id: "si-a", name: "Item A", qty: "3.000" }],
};

/** S0004: a posted sale to Acme, 5 × Item A, with ₹3,000 taxable still creditable. */
const S0004 = {
  ...ENTRY_DRAFT,
  id: "v-s4",
  number: "S0004",
  date: "2026-11-10",
  status: "posted",
  lines: [
    { id: "x1", ledger_id: "l-acme", line_no: 1, debit: "5900.00", credit: "0.00" },
  ],
  items: [
    {
      line_no: 1,
      stock_item_id: "si-a",
      name: "Item A",
      qty: "5.000",
      unit: "NOS",
      rate: "1000.00",
      value: "5000.00",
      gst_rate: "18",
      is_contra: false,
    },
  ],
  gst_lines: [
    {
      line_no: 1,
      hsn_sac: null,
      gst_rate: "18",
      taxable_value: "5000.00",
      igst: "0.00",
      cgst: "450.00",
      sgst: "450.00",
      cess: "0.00",
      qty: null,
      uqc: null,
    },
  ],
  note_balance: BALANCE,
  notes: [],
} as unknown as Voucher;

/** a supplier's invoice P0002 on Sunrise */
const P0002 = {
  ...S0004,
  id: "v-p2",
  number: "P0002",
  voucher_type_id: "vt-purchase",
  party_invoice_no: "SUP/9",
  invoice_no: "SUP/9",
  lines: [{ id: "x2", ledger_id: "l-sun", line_no: 1, debit: "0.00", credit: "1180.00" }],
  items: [],
  note_balance: { by_rate: BALANCE.by_rate, items: [] },
} as unknown as Voucher;

const NOTE_PREVIEW: EntryPreview = {
  ...SALES_PREVIEW,
  type: "credit_note",
  voucher_type_name: "Credit Note",
  note_balance: BALANCE,
  gst_warnings: ["Past the GST time limit for notes on this invoice (30 Nov after its financial year)"],
};

let root: Root;
let host: HTMLDivElement;
const flush = (ms = 50) =>
  act(async () => {
    await vi.advanceTimersByTimeAsync(ms);
  });
const settle = async () => {
  await flush(PREVIEW_DEBOUNCE_MS + 50);
  await flush();
};

async function mount(
  props: {
    initialType?: "credit_note" | "debit_note" | "sales";
    initialAgainstId?: string;
    allowItems?: boolean;
    allowNotes?: boolean;
  } = {}
) {
  act(() => root.unmount());
  root = createRoot(host);
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  act(() =>
    root.render(
      <QueryClientProvider client={qc}>
        <EntryBuilder allowItems allowNotes initialType="credit_note" {...props} />
      </QueryClientProvider>
    )
  );
  await flush();
}

const field = <T extends HTMLElement>(name: string) =>
  host.querySelector<T>(`[name="${name}"]`);
function setVal(el: HTMLInputElement | HTMLSelectElement, v: string, ev: string) {
  act(() => {
    Object.getOwnPropertyDescriptor(Object.getPrototypeOf(el), "value")!.set!.call(el, v);
    el.dispatchEvent(new Event(ev, { bubbles: true }));
  });
}
const choose = (n: string, v: string) => setVal(field<HTMLSelectElement>(n)!, v, "change");
const type = (n: string, v: string) => setVal(field<HTMLInputElement>(n)!, v, "input");
const button = (label: string) =>
  [...host.querySelectorAll("button")].find((b) => b.textContent?.trim().startsWith(label));
const click = async (el: Element | null | undefined) => {
  act(() => (el as HTMLElement).click());
  await flush();
};
const lastIntent = () => vi.mocked(api.previewEntry).mock.calls.at(-1)?.[0];

beforeEach(() => {
  vi.useFakeTimers();
  vi.setSystemTime(new Date("2026-12-01T10:00:00"));
  router.push.mockReset();
  vi.mocked(api.listFinancialYears).mockReset().mockResolvedValue([FY]);
  vi.mocked(api.listLedgers).mockReset().mockResolvedValue(ENTRY_LEDGERS);
  vi.mocked(api.listStockGroups).mockReset().mockResolvedValue([]);
  vi.mocked(api.getStockItems)
    .mockReset()
    .mockResolvedValue({ ...S1_STOCK.stock, items: [S5_ITEM_A, S5_ITEM_B] });
  vi.mocked(api.listVoucherTypes).mockReset().mockResolvedValue(TYPES);
  vi.mocked(api.listVouchers).mockReset().mockResolvedValue([S0004, P0002]);
  vi.mocked(api.getVoucher).mockReset().mockImplementation(async (id) => (id === "v-p2" ? P0002 : S0004));
  vi.mocked(api.previewEntry).mockReset().mockResolvedValue(NOTE_PREVIEW);
  vi.mocked(api.createEntry).mockReset().mockResolvedValue({ ...ENTRY_DRAFT, id: "v-cn" });
  vi.mocked(api.postVoucher).mockReset();
  host = document.createElement("div");
  document.body.appendChild(host);
  root = createRoot(host);
});
afterEach(() => {
  act(() => root.unmount());
  host.remove();
  vi.useRealTimers();
});

describe("New entry — Credit / Debit note tabs (plan 0018 B4)", () => {
  it("offers the two note tabs on the full page only", async () => {
    await mount();
    expect(host.querySelector('[data-entry-type="credit_note"]')).toBeTruthy();
    expect(host.querySelector('[data-entry-type="debit_note"]')).toBeTruthy();
    await mount({ allowNotes: false, initialType: "sales" });
    expect(host.querySelector('[data-entry-type="credit_note"]')).toBeNull();
  });

  it("a credit note lists only the customer's posted Sales as originals; a debit note the supplier's Purchases", async () => {
    await mount();
    act(() => void 0);
    expect(field<HTMLSelectElement>("againstVoucherId")!.disabled).toBe(true);
    choose("party", "l-acme");
    await flush();
    const opts = [...field<HTMLSelectElement>("againstVoucherId")!.options].map((o) => o.value);
    expect(opts).toEqual(["", "v-s4"]);

    await click(host.querySelector('[data-entry-type="debit_note"]'));
    choose("party", "l-sun");
    await flush();
    expect(
      [...field<HTMLSelectElement>("againstVoucherId")!.options].map((o) => o.value)
    ).toEqual(["", "v-p2"]);
  });

  it("picking an original pre-fills the rate and remaining taxable value and shows what is left", async () => {
    await mount();
    choose("party", "l-acme");
    await flush();
    choose("againstVoucherId", "v-s4");
    await flush();
    expect(field<HTMLInputElement>("taxableValue")!.value).toBe("3000.00");
    expect(field<HTMLSelectElement>("gstRate")!.value).toBe("18");
    const bal = host.querySelector("[data-note-balance]")!;
    expect(bal.textContent).toContain("Still creditable on S0004");
    expect(bal.textContent).toContain("₹3,000.00");
    // linked: the typed-original fields are gone, place of supply follows the original
    expect(field("originalInvoiceNo")).toBeNull();
    expect(field("placeOfSupply")).toBeNull();
  });

  it("sends against_voucher_id (and no typed original) once linked, with the reason", async () => {
    await mount();
    choose("party", "l-acme");
    await flush();
    choose("againstVoucherId", "v-s4");
    await flush();
    choose("noteReason", "price_change");
    await settle();
    expect(lastIntent()).toEqual({
      type: "credit_note",
      fy_id: "fy-1",
      date: "2026-12-01",
      party_ledger_id: "l-acme",
      note_reason: "price_change",
      against_voucher_id: "v-s4",
      taxable_value: "3000.00",
      gst_rate: "18",
    });
    // the preview's note_balance and warning are shown
    expect(host.querySelector("[data-gst-warning]")?.textContent).toContain(
      "Past the GST time limit"
    );
  });

  it("without an original, the original invoice no. and date are required; the reason is required", async () => {
    await mount();
    choose("party", "l-acme");
    type("taxableValue", "1000");
    await settle();
    expect(vi.mocked(api.previewEntry)).not.toHaveBeenCalled();
    expect(host.textContent).toContain(
      "Pick the original invoice, or enter its invoice no. and date"
    );
    type("originalInvoiceNo", "INV-77");
    type("originalInvoiceDate", "2026-11-01");
    await settle();
    expect(host.textContent).toContain("Choose a reason for the note");
    expect(vi.mocked(api.previewEntry)).not.toHaveBeenCalled();
    choose("noteReason", "other");
    await settle();
    expect(lastIntent()).toMatchObject({
      type: "credit_note",
      original_invoice_no: "INV-77",
      original_invoice_date: "2026-11-01",
      note_reason: "other",
      taxable_value: "1000.00",
      gst_rate: "18",
      place_of_supply: "auto",
    });
    expect(lastIntent()).not.toHaveProperty("against_voucher_id");
  });

  it("items are only offered for the reason Return, and switching away drops them", async () => {
    await mount();
    choose("party", "l-acme");
    await flush();
    expect(host.querySelector('[data-mode="items"]')).toBeNull();
    choose("againstVoucherId", "v-s4");
    await flush();
    choose("noteReason", "return");
    await flush();
    // linked original with items + Return → the remaining items are pre-filled
    expect(host.querySelector('[data-mode="items"]')?.getAttribute("aria-pressed")).toBe("true");
    expect(field<HTMLInputElement>("qty-0")!.value).toBe("3.000");
    expect(field<HTMLInputElement>("rate-0")!.value).toBe("1000.00");
    await settle();
    expect(lastIntent()).toMatchObject({
      note_reason: "return",
      against_voucher_id: "v-s4",
      items: [{ stock_item_id: "si-a", qty: "3.000", rate: "1000.00", gst_rate: "18" }],
    });
    expect(lastIntent()).not.toHaveProperty("taxable_value");

    choose("noteReason", "price_change");
    await settle();
    expect(host.querySelector('[data-mode="items"]')).toBeNull();
    expect(field("qty-0")).toBeNull();
    expect(lastIntent()).toHaveProperty("taxable_value", "3000.00");
    expect(lastIntent()).not.toHaveProperty("items");
  });

  it("a debit note shows the supplier's credit note no./date and sends them as party_invoice_no/date", async () => {
    await mount({ initialType: "debit_note" });
    choose("party", "l-sun");
    await flush();
    choose("againstVoucherId", "v-p2");
    await flush();
    choose("noteReason", "price_change");
    type("partyInvoiceNo", "SCN-5");
    type("partyInvoiceDate", "2026-11-30");
    await settle();
    expect(lastIntent()).toMatchObject({
      type: "debit_note",
      against_voucher_id: "v-p2",
      party_invoice_no: "SCN-5",
      party_invoice_date: "2026-11-30",
    });
    expect(host.querySelector("[data-note-balance]")?.textContent).toContain(
      "Still debitable on P0002"
    );
    // a credit note has no such fields
    await click(host.querySelector('[data-entry-type="credit_note"]'));
    expect(field("partyInvoiceNo")).toBeNull();
  });

  it("a debit note shows Reverse charge read-only from its original and never sends it (E-C3)", async () => {
    vi.mocked(api.getVoucher).mockImplementation(async (id) =>
      id === "v-p2" ? ({ ...P0002, reverse_charge: true } as Voucher) : S0004
    );
    await mount({ initialType: "debit_note" });
    choose("party", "l-sun");
    await flush();
    choose("againstVoucherId", "v-p2");
    await flush();
    choose("noteReason", "price_change");
    await settle();
    const box = field<HTMLInputElement>("reverseCharge")!;
    expect(box.checked).toBe(true);
    expect(box.disabled).toBe(true);
    expect(host.textContent).toContain("Follows the original invoice.");
    expect(lastIntent()).not.toHaveProperty("reverse_charge");
    // never on a credit note
    await click(host.querySelector('[data-entry-type="credit_note"]'));
    expect(field("reverseCharge")).toBeNull();
  });

  it("opens linked and pre-filled when launched from the invoice (Issue credit note)", async () => {
    await mount({ initialAgainstId: "v-s4" });
    await flush();
    expect(field<HTMLSelectElement>("party")!.value).toBe("l-acme");
    expect(field<HTMLSelectElement>("againstVoucherId")!.value).toBe("v-s4");
    expect(field<HTMLSelectElement>("noteReason")!.value).toBe("return");
    expect(field<HTMLInputElement>("qty-0")!.value).toBe("3.000");
    expect(host.querySelector("[data-note-balance]")?.textContent).toContain("S0004");
  });

  it("shows the server's 409 limit message on save, verbatim", async () => {
    const msg = "Only ₹3,000.00 taxable at 18% is left to credit on S0004";
    vi.mocked(api.createEntry).mockRejectedValue(new ApiError(msg, 409, msg));
    await mount();
    choose("party", "l-acme");
    await flush();
    choose("againstVoucherId", "v-s4");
    await flush();
    choose("noteReason", "other");
    type("taxableValue", "9000");
    await settle();
    await click(button("Save draft"));
    await flush();
    expect(host.querySelector('[role="alert"]')?.textContent).toBe(msg);
    expect(router.push).not.toHaveBeenCalled();
  });

  it("a 409 on preview is shown inline too", async () => {
    const msg = "Item Item A: only 3 left to return on S0004";
    vi.mocked(api.previewEntry).mockRejectedValue(new ApiError(msg, 409, msg));
    await mount();
    choose("party", "l-acme");
    await flush();
    choose("againstVoucherId", "v-s4");
    await flush();
    choose("noteReason", "other");
    await settle();
    expect(host.textContent).toContain(msg);
  });
});
