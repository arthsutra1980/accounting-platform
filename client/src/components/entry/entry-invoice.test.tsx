import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { toast } from "sonner";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import * as api from "@/lib/api";
import type { EntryPreview, EntryType } from "@/lib/api/types";
import { PREVIEW_DEBOUNCE_MS } from "@/lib/books-queries";
import {
  BANK_WARN,
  CASH_OK,
  K9_BLOCK,
  paymentWith,
} from "@/test/fixtures/company";
import {
  ACCOUNT_GROUPS,
  ENTRY_DRAFT,
  ENTRY_LEDGERS,
  EXEMPT_SALES_PREVIEW,
  FY,
  PAYMENT_PREVIEW,
  PURCHASE_PREVIEW,
  RECEIPT_PREVIEW,
  SALES_PREVIEW,
} from "@/test/fixtures/entry";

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
const previewRows = () =>
  [...host.querySelectorAll("tbody tr")].map((tr) =>
    [...tr.querySelectorAll("td")].map((td) => td.textContent)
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
  vi.mocked(toast.error).mockReset();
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


const PURCHASE_WITH_GST: EntryPreview = {
  ...PURCHASE_PREVIEW,
  gst: {
    place_of_supply: "21",
    place_of_supply_name: "Odisha",
    party_gstin: "21ABCDE1234F1Z5",
    lines: [
      {
        line_no: 1,
        hsn_sac: "7208",
        gst_rate: "18",
        taxable_value: "999.99",
        igst: "0.00",
        cgst: "90.00",
        sgst: "90.00",
        cess: "0.00",
        qty: null,
        uqc: null,
      },
    ],
  },
  gst_warnings: ["Supplier invoice no. is required to post"],
};

async function fillPurchase() {
  await choose("party", "l-sun");
  await type("taxableValue", "999.99");
  await choose("placeOfSupply", "intra");
}
const click = async (label: string) => {
  await act(async () => button(label)!.click());
  await flush();
};

describe("EntryBuilder — invoice identity (plan 0018 A6)", () => {
  beforeEach(() => {
    auth.role = "finance_manager";
  });

  it("Purchase shows Supplier invoice no. + Invoice date; Sales shows only the optional External invoice no.", async () => {
    await mount("purchase");
    expect(field("partyInvoiceNo")).toBeTruthy();
    expect(field("partyInvoiceDate")).toBeTruthy();
    expect(field("externalInvoiceNo")).toBeNull();
    await mount("sales");
    expect(field("externalInvoiceNo")).toBeTruthy();
    expect(field("partyInvoiceNo")).toBeNull();
    await mount("receipt");
    expect(field("partyInvoiceNo")).toBeNull();
    expect(field("externalInvoiceNo")).toBeNull();
  });

  it("the Quick voucher (compact) builder has the same fields", async () => {
    await mount("purchase", true);
    expect(field("partyInvoiceNo")).toBeTruthy();
    expect(field("partyInvoiceDate")).toBeTruthy();
  });

  it("the preview request and the saved draft carry the typed invoice fields", async () => {
    vi.mocked(api.previewEntry).mockResolvedValue(PURCHASE_WITH_GST);
    vi.mocked(api.createEntry).mockResolvedValue(ENTRY_DRAFT);
    await mount("purchase");
    await fillPurchase();
    await type("partyInvoiceNo", "AT/001");
    await type("partyInvoiceDate", "2026-11-28");
    await settlePreview();
    const sent = vi.mocked(api.previewEntry).mock.calls.at(-1)![0];
    expect(sent.party_invoice_no).toBe("AT/001");
    expect(sent.party_invoice_date).toBe("2026-11-28");
    await click("Save draft");
    expect(vi.mocked(api.createEntry).mock.calls[0][0]).toMatchObject({
      party_invoice_no: "AT/001",
      party_invoice_date: "2026-11-28",
    });
  });

  it("sales sends the optional external invoice no.", async () => {
    vi.mocked(api.previewEntry).mockResolvedValue(SALES_PREVIEW);
    await mount("sales");
    await choose("party", "l-acme");
    await type("taxableValue", "10000");
    await type("externalInvoiceNo", "EXT-77");
    await settlePreview();
    expect(vi.mocked(api.previewEntry).mock.calls.at(-1)![0]).toMatchObject({
      external_invoice_no: "EXT-77",
    });
  });

  it("Save & post is blocked for a Regular supplier without invoice no./date; Save draft is not", async () => {
    vi.mocked(api.previewEntry).mockResolvedValue(PURCHASE_PREVIEW);
    await mount("purchase");
    await fillPurchase();
    await settlePreview();
    expect(button("Save draft")!.disabled).toBe(false);
    expect(button("Save & post")!.disabled).toBe(true);
    expect(host.querySelector("[data-post-needs]")?.textContent).toContain(
      "Enter the supplier's invoice no. and date before posting"
    );
    await type("partyInvoiceNo", "AT/001");
    await settlePreview();
    expect(button("Save & post")!.disabled).toBe(true); // date still missing
    await type("partyInvoiceDate", "2026-11-28");
    await settlePreview();
    expect(button("Save & post")!.disabled).toBe(false);
    expect(host.querySelector("[data-post-needs]")).toBeNull();
  });

  it("an unregistered supplier posts without an invoice no.", async () => {
    vi.mocked(api.listParties).mockResolvedValue(
      PARTIES({ ...REGULAR_SUP, gstin: null, registration_type: "Unregistered" })
    );
    vi.mocked(api.previewEntry).mockResolvedValue(PURCHASE_PREVIEW);
    await mount("purchase");
    await fillPurchase();
    await settlePreview();
    expect(button("Save & post")!.disabled).toBe(false);
  });

  it("sales never needs an invoice no. to post", async () => {
    vi.mocked(api.previewEntry).mockResolvedValue(SALES_PREVIEW);
    await mount("sales");
    await choose("party", "l-acme");
    await type("taxableValue", "10000");
    await settlePreview();
    expect(button("Save & post")!.disabled).toBe(false);
  });

  it("shows the GST breakdown and the server's gst_warnings in the preview", async () => {
    vi.mocked(api.previewEntry).mockResolvedValue(PURCHASE_WITH_GST);
    await mount("purchase");
    await fillPurchase();
    await settlePreview();
    const gst = host.querySelector("[data-gst-breakdown]")!;
    expect(gst.textContent).toContain("Odisha");
    expect(gst.textContent).toContain("21ABCDE1234F1Z5");
    expect(gst.querySelector("table")?.textContent).toContain("7208");
    expect(
      [...host.querySelectorAll("[data-gst-warning]")].map((e) => e.textContent)
    ).toEqual(["Supplier invoice no. is required to post"]);
  });

  it("a 409 refusal on post (duplicate) is shown as the server's message", async () => {
    vi.mocked(api.previewEntry).mockResolvedValue(PURCHASE_PREVIEW);
    vi.mocked(api.createEntry).mockResolvedValue(ENTRY_DRAFT);
    vi.mocked(api.postVoucher).mockRejectedValue(
      new api.ApiError(
        "x",
        409,
        "Supplier invoice AT/001 from 21ABCDE1234F1Z5 is already posted as PUR/0007"
      )
    );
    await mount("purchase");
    await fillPurchase();
    await type("partyInvoiceNo", "AT/001");
    await type("partyInvoiceDate", "2026-11-28");
    await settlePreview();
    await click("Save & post");
    expect(toast.error).toHaveBeenCalledWith(
      expect.stringContaining(
        "Supplier invoice AT/001 from 21ABCDE1234F1Z5 is already posted as PUR/0007"
      )
    );
    expect(router.push).toHaveBeenCalledWith("/books/vouchers/v-new");
  });

  it("an invoice date after the entry date is flagged and nothing is sent", async () => {
    vi.mocked(api.previewEntry).mockResolvedValue(PURCHASE_PREVIEW);
    await mount("purchase");
    await fillPurchase();
    await type("partyInvoiceDate", "2027-01-01");
    await settlePreview();
    expect(host.textContent).toContain("Invoice date can't be after the entry date");
    expect(button("Save draft")!.disabled).toBe(true);
  });
});
