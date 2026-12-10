import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import * as api from "@/lib/api";
import type { EntryPreview, EntryType } from "@/lib/api/types";
import { PREVIEW_DEBOUNCE_MS } from "@/lib/books-queries";
import { ENTRY_LEDGERS, FY, PURCHASE_PREVIEW } from "@/test/fixtures/entry";

import type { PartiesList, PartyRow } from "@/lib/api/types";
import { M2_ACME } from "@/test/fixtures/masters";

import { EntryBuilder } from "./entry-builder";

const REGULAR_SUP: PartyRow = {
  ...M2_ACME,
  party_id: "p-sun",
  ledger_id: "l-sun",
  name: "Sunrise Supplies",
  gstin: "21ABCDE1234F1Z5",
  registration_type: "Regular",
};
const PARTIES = (...suppliers: PartyRow[]) =>
  ({ fy_id: "fy-1", customers: [], suppliers }) as PartiesList;

vi.mock("@/lib/api", async (original) => ({
  ...(await original<typeof import("@/lib/api")>()),
  listFinancialYears: vi.fn(),
  listLedgers: vi.fn(),
  listParties: vi.fn(),
  listAccountGroups: vi.fn(),
  previewEntry: vi.fn(),
  createEntry: vi.fn(),
  createLedger: vi.fn(),
  postVoucher: vi.fn(),
}));
const auth = vi.hoisted(() => ({ role: "accountant" as string | null }));
vi.mock("@/lib/auth/auth-context", () => ({
  useAuth: () => ({
    activeCompany: { id: "c1", name: "Co", role: auth.role },
    activeOrg: null,
  }),
}));
const router = vi.hoisted(() => ({ push: vi.fn() }));
vi.mock("next/navigation", () => ({ useRouter: () => router }));
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

(
  globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }
).IS_REACT_ACT_ENVIRONMENT = true;

let root: Root;
let host: HTMLDivElement;

const flush = (ms = 50) =>
  act(async () => {
    await vi.advanceTimersByTimeAsync(ms);
  });

async function mount(type: EntryType = "sales", compact = false) {
  act(() => root.unmount());
  root = createRoot(host);
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  act(() =>
    root.render(
      <QueryClientProvider client={qc}>
        <EntryBuilder initialType={type} compact={compact} />
      </QueryClientProvider>
    )
  );
  await flush();
}

const field = <T extends HTMLElement>(name: string) =>
  host.querySelector<T>(`[name="${name}"]`)!;

async function choose(name: string, value: string) {
  const el = field<HTMLSelectElement>(name);
  act(() => {
    Object.getOwnPropertyDescriptor(
      HTMLSelectElement.prototype,
      "value"
    )!.set!.call(el, value);
    el.dispatchEvent(new Event("change", { bubbles: true }));
  });
}
async function type(name: string, value: string) {
  const el = field<HTMLInputElement>(name);
  act(() => {
    Object.getOwnPropertyDescriptor(
      HTMLInputElement.prototype,
      "value"
    )!.set!.call(el, value);
    el.dispatchEvent(new Event("input", { bubbles: true }));
  });
}
const button = (label: string) =>
  [...host.querySelectorAll("button")].find((b) =>
    b.textContent?.trim().startsWith(label)
  );
async function settlePreview() {
  await flush(PREVIEW_DEBOUNCE_MS + 50);
  await flush();
}

beforeEach(() => {
  vi.useFakeTimers();
  vi.setSystemTime(new Date("2026-12-01T10:00:00"));
  auth.role = "accountant";
  router.push.mockReset();
  vi.mocked(api.listFinancialYears).mockReset().mockResolvedValue([FY]);
  vi.mocked(api.listLedgers).mockReset().mockResolvedValue(ENTRY_LEDGERS);
  vi.mocked(api.listParties).mockReset().mockResolvedValue(PARTIES(REGULAR_SUP));
  vi.mocked(api.previewEntry).mockReset();
  vi.mocked(api.createEntry).mockReset();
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



/** E-C3 example: intra-state GTA freight 10,000 @5% under reverse charge. */
const RCM_PREVIEW: EntryPreview = {
  ...PURCHASE_PREVIEW,
  lines: [
    { ledger_id: "l-pur5", ledger_name: "Purchase GST 5%", role: "nominal", debit: "10000.00", credit: "0.00", will_create: false },
    { ledger_id: null, ledger_name: "Input CGST (RCM)", role: "tax", debit: "250.00", credit: "0.00", will_create: true },
    { ledger_id: null, ledger_name: "Input SGST (RCM)", role: "tax", debit: "250.00", credit: "0.00", will_create: true },
    { ledger_id: null, ledger_name: "Output CGST (RCM)", role: "tax", debit: "0.00", credit: "250.00", will_create: true },
    { ledger_id: null, ledger_name: "Output SGST (RCM)", role: "tax", debit: "0.00", credit: "250.00", will_create: true },
    { ledger_id: "l-sun", ledger_name: "Sunrise Supplies", role: "party", debit: "0.00", credit: "10000.00", will_create: false },
  ],
  total_debit: "10500.00",
  total_credit: "10500.00",
  tax: {
    split: "cgst_sgst",
    cgst: "250.00",
    sgst: "250.00",
    igst: "0.00",
    round_off: "0.00",
    invoice_total: "10000.00",
    reverse_charge: true,
    cess: "0.00",
  },
};
const RCM_SUP: PartyRow = { ...REGULAR_SUP, reverse_charge_default: true };

async function fillPurchase() {
  await choose("party", "l-sun");
  await type("taxableValue", "10000");
}
const box = () => field<HTMLInputElement>("reverseCharge");
const lastIntent = () => vi.mocked(api.previewEntry).mock.calls.at(-1)?.[0];
async function toggle() {
  await act(async () => box().click());
  await flush();
}

describe("EntryBuilder — reverse charge (plan 0018 E2)", () => {
  it("only Purchase has the Reverse charge box (not Sales, Receipt or Payment)", async () => {
    await mount("purchase");
    expect(box()).toBeTruthy();
    for (const t of ["sales", "receipt", "payment"] as EntryType[]) {
      await mount(t);
      expect(box()).toBeNull();
    }
  });

  it("is pre-ticked from the supplier's reverse_charge_default and sends nothing until changed", async () => {
    vi.mocked(api.listParties).mockResolvedValue(PARTIES(RCM_SUP));
    vi.mocked(api.previewEntry).mockResolvedValue(RCM_PREVIEW);
    await mount("purchase");
    expect(box().checked).toBe(false);
    await fillPurchase();
    await settlePreview();
    expect(box().checked).toBe(true);
    expect(lastIntent()).not.toHaveProperty("reverse_charge");
  });

  it("unticking sends reverse_charge=false and shows the server's warning (non-blocking)", async () => {
    vi.mocked(api.listParties).mockResolvedValue(PARTIES(RCM_SUP));
    vi.mocked(api.previewEntry).mockResolvedValue({
      ...PURCHASE_PREVIEW,
      gst_warnings: ["this supplier is usually under reverse charge"],
    });
    await mount("purchase");
    await fillPurchase();
    await settlePreview();
    await toggle();
    await settlePreview();
    expect(box().checked).toBe(false);
    expect(lastIntent()).toMatchObject({ reverse_charge: false });
    expect(
      [...host.querySelectorAll("[data-gst-warning]")].map((e) => e.textContent)
    ).toEqual(["this supplier is usually under reverse charge"]);
    expect(button("Save draft")!.disabled).toBe(false);
  });

  it("ticking it for an ordinary supplier sends reverse_charge=true; a new supplier resets the choice", async () => {
    vi.mocked(api.listParties).mockResolvedValue(
      PARTIES(REGULAR_SUP, { ...RCM_SUP, party_id: "p-x", ledger_id: "l-pur" })
    );
    vi.mocked(api.previewEntry).mockResolvedValue(PURCHASE_PREVIEW);
    await mount("purchase");
    await fillPurchase();
    await settlePreview();
    expect(box().checked).toBe(false);
    await toggle();
    await settlePreview();
    expect(lastIntent()).toMatchObject({ reverse_charge: true });
    await choose("party", "l-sun");
    await settlePreview();
    expect(box().checked).toBe(false);
  });

  it("the preview shows the RCM lines (new ledgers marked) and that the supplier is owed taxable only", async () => {
    vi.mocked(api.listParties).mockResolvedValue(PARTIES(RCM_SUP));
    vi.mocked(api.previewEntry).mockResolvedValue(RCM_PREVIEW);
    await mount("purchase");
    await fillPurchase();
    await settlePreview();
    const text = host.textContent ?? "";
    expect(text).toContain("Input CGST (RCM)");
    expect(text).toContain("Output SGST (RCM)");
    expect(text).toContain("(new ledger)");
    const note = host.querySelector("[data-rcm-note]")!;
    expect(note.textContent).toContain("₹10,000.00");
    expect(note.textContent).toContain("taxable value only");
  });

  it("no RCM note on a forward-charge preview", async () => {
    vi.mocked(api.previewEntry).mockResolvedValue(PURCHASE_PREVIEW);
    await mount("purchase");
    await fillPurchase();
    await settlePreview();
    expect(host.querySelector("[data-rcm-note]")).toBeNull();
  });
});

describe("EntryBuilder — cess (plan 0018 E4)", () => {
  const CESS_PREVIEW: EntryPreview = {
    ...PURCHASE_PREVIEW,
    tax: { ...PURCHASE_PREVIEW.tax!, cess: "120.00", invoice_total: "1300.00" },
  };

  it("money-only: the optional Cess % is sent only when typed, and checked", async () => {
    vi.mocked(api.previewEntry).mockResolvedValue(PURCHASE_PREVIEW);
    await mount("purchase");
    await fillPurchase();
    await settlePreview();
    expect(lastIntent()).not.toHaveProperty("cess_rate");
    await type("cessRate", "12");
    await settlePreview();
    expect(lastIntent()).toMatchObject({ taxable_value: "10000.00", gst_rate: "18", cess_rate: "12" });
    vi.mocked(api.previewEntry).mockClear();
    await type("cessRate", "-1");
    await settlePreview();
    expect(api.previewEntry).not.toHaveBeenCalled();
    expect(host.querySelector('[role="alert"]')?.textContent).toContain("Cess is a % from 0 to 400");
    expect(button("Save draft")!.disabled).toBe(true);
  });

  it("sales has it too; receipt does not", async () => {
    await mount("sales");
    expect(field("cessRate")).toBeTruthy();
    await mount("receipt");
    expect(field("cessRate")).toBeNull();
  });

  it("the preview shows the cess total with the invoice total, and the GST lines' cess", async () => {
    vi.mocked(api.previewEntry).mockResolvedValue({
      ...CESS_PREVIEW,
      gst: {
        place_of_supply: "21",
        place_of_supply_name: "Odisha",
        party_gstin: null,
        lines: [
          { line_no: 1, hsn_sac: "2701", gst_rate: "5", taxable_value: "1000.00", igst: "0.00", cgst: "25.00", sgst: "25.00", cess: "120.00", qty: null, uqc: null },
        ],
      },
    });
    await mount("purchase");
    await fillPurchase();
    await type("cessRate", "12");
    await settlePreview();
    const t = host.querySelector("[data-tax-cess]")!.textContent;
    expect(t).toContain("₹120.00");
    expect(t).toContain("₹1,300.00");
    const line = host.querySelector("[data-gst-line]")!;
    expect([...line.querySelectorAll("td")].map((c) => c.textContent)[6]).toBe("₹120.00");
  });

  it("no cess line when the entry has none", async () => {
    vi.mocked(api.previewEntry).mockResolvedValue(PURCHASE_PREVIEW);
    await mount("purchase");
    await fillPurchase();
    await settlePreview();
    expect(host.querySelector("[data-tax-cess]")).toBeNull();
  });
});
