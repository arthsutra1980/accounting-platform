import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import * as api from "@/lib/api";
import type { EntryPreview, EntryType } from "@/lib/api/types";
import { PREVIEW_DEBOUNCE_MS } from "@/lib/books-queries";
import {
  ENTRY_LEDGERS,
  EXEMPT_SALES_PREVIEW,
  FY,
  PAYMENT_PREVIEW,
  PURCHASE_PREVIEW,
  RECEIPT_PREVIEW,
  SALES_PREVIEW,
} from "@/test/fixtures/entry";

import { EntryBuilder } from "./entry-builder";

vi.mock("@/lib/api", async (original) => ({
  ...(await original<typeof import("@/lib/api")>()),
  listFinancialYears: vi.fn(),
  listLedgers: vi.fn(),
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

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT =
  true;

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
    Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, "value")!.set!.call(el, value);
    el.dispatchEvent(new Event("change", { bubbles: true }));
  });
}
async function type(name: string, value: string) {
  const el = field<HTMLInputElement>(name);
  act(() => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!.call(el, value);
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
  vi.mocked(api.listFinancialYears).mockReset().mockResolvedValue([FY]);
  vi.mocked(api.listLedgers).mockReset().mockResolvedValue(ENTRY_LEDGERS);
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

async function fillSales(taxable = "10000") {
  await choose("party", "l-acme");
  await type("taxableValue", taxable);
  await choose("placeOfSupply", "inter");
}

describe("EntryBuilder — server-rendered preview (FE3)", () => {
  it("sends nothing until the entry is complete, and offers only customers for a Sale", async () => {
    await mount("sales");
    const parties = [...field<HTMLSelectElement>("party").options].map((o) => o.value);
    expect(parties).toEqual(["", "l-acme"]);
    await type("taxableValue", "10000");
    await settlePreview();
    expect(api.previewEntry).not.toHaveBeenCalled();
    expect(host.textContent).toContain("Fill in the entry");
  });

  it("Sales: renders the server's lines in order, with (new ledger) and Balanced", async () => {
    vi.mocked(api.previewEntry).mockResolvedValue(SALES_PREVIEW);
    await mount("sales");
    await fillSales();
    await settlePreview();
    expect(api.previewEntry).toHaveBeenLastCalledWith({
      type: "sales",
      fy_id: "fy-1",
      date: "2026-12-01",
      party_ledger_id: "l-acme",
      taxable_value: "10000.00",
      gst_rate: "18",
      place_of_supply: "inter",
    });
    expect(previewRows()).toEqual([
      ["Acme Traders", "₹11,800.00", "—"],
      ["Sales GST 18%(new ledger)", "—", "₹10,000.00"],
      ["Output IGST", "—", "₹1,800.00"],
    ]);
    expect(host.querySelector("tfoot")!.textContent).toContain("Balanced");
    expect(host.textContent).toContain(SALES_PREVIEW.note);
  });

  it("each type renders its preview lines as the server ordered them", async () => {
    const cases: [EntryType, EntryPreview, () => Promise<void>][] = [
      ["purchase", PURCHASE_PREVIEW, async () => {
        await choose("party", "l-sun");
        await type("taxableValue", "999.99");
        await choose("placeOfSupply", "intra");
      }],
      ["sales", EXEMPT_SALES_PREVIEW, async () => {
        await choose("party", "l-acme");
        await type("taxableValue", "1000");
        await choose("gstRate", "0");
      }],
      ["receipt", RECEIPT_PREVIEW, async () => {
        await choose("party", "l-acme");
        await choose("cashBank", "l-hdfc");
        await type("amount", "5000");
      }],
      ["payment", PAYMENT_PREVIEW, async () => {
        await choose("payTo", "expense");
        await choose("expense", "l-rent");
        await choose("cashBank", "l-cash");
        await type("amount", "2500");
      }],
    ];
    for (const [t, preview, fill] of cases) {
      vi.mocked(api.previewEntry).mockResolvedValue(preview);
      await mount(t);
      await fill();
      await settlePreview();
      expect(previewRows().map((r) => r[0])).toEqual(
        preview.lines.map((l) => l.ledger_name)
      );
      expect(previewRows().map((r) => r.slice(1))).toEqual(
        preview.lines.map((l) => [
          l.debit === "0.00" ? "—" : expect.stringContaining(l.debit.split(".")[1]),
          l.credit === "0.00" ? "—" : expect.stringContaining(l.credit.split(".")[1]),
        ])
      );
      if (preview === PURCHASE_PREVIEW)
        // C6 fixture 2: Dr Round Off 0.01, exactly as the server sent it
        expect(previewRows()).toContainEqual(["Round Off", "₹0.01", "—"]);
    }
    expect(api.previewEntry).toHaveBeenCalledWith(
      expect.objectContaining({ type: "payment", pay_to: "expense", expense_ledger_id: "l-rent" })
    );
  });

  it("a 422 detail shows inline under the form", async () => {
    vi.mocked(api.previewEntry).mockRejectedValue(
      new api.ApiError("generic", 422, "place_of_supply: party has no state code; pick intra or inter")
    );
    await mount("sales");
    await choose("party", "l-acme");
    await type("taxableValue", "100");
    await settlePreview();
    const alert = host.querySelector('[role="alert"]');
    expect(alert?.textContent).toBe(
      "place_of_supply: party has no state code; pick intra or inter"
    );
  });
});
