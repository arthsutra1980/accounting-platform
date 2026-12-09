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

import { EntryBuilder } from "./entry-builder";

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
  vi.mocked(api.listParties)
    .mockReset()
    .mockResolvedValue({ fy_id: "fy-1", customers: [], suppliers: [] });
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
    const parties = [...field<HTMLSelectElement>("party").options].map(
      (o) => o.value
    );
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
      [
        "purchase",
        PURCHASE_PREVIEW,
        async () => {
          await choose("party", "l-sun");
          await type("taxableValue", "999.99");
          await choose("placeOfSupply", "intra");
        },
      ],
      [
        "sales",
        EXEMPT_SALES_PREVIEW,
        async () => {
          await choose("party", "l-acme");
          await type("taxableValue", "1000");
          await choose("gstRate", "0");
        },
      ],
      [
        "receipt",
        RECEIPT_PREVIEW,
        async () => {
          await choose("party", "l-acme");
          await choose("cashBank", "l-hdfc");
          await type("amount", "5000");
        },
      ],
      [
        "payment",
        PAYMENT_PREVIEW,
        async () => {
          await choose("payTo", "expense");
          await choose("expense", "l-rent");
          await choose("cashBank", "l-cash");
          await type("amount", "2500");
        },
      ],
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
          l.debit === "0.00"
            ? "—"
            : expect.stringContaining(l.debit.split(".")[1]),
          l.credit === "0.00"
            ? "—"
            : expect.stringContaining(l.credit.split(".")[1]),
        ])
      );
      if (preview === PURCHASE_PREVIEW)
        // C6 fixture 2: Dr Round Off 0.01, exactly as the server sent it
        expect(previewRows()).toContainEqual(["Round Off", "₹0.01", "—"]);
    }
    expect(api.previewEntry).toHaveBeenCalledWith(
      expect.objectContaining({
        type: "payment",
        pay_to: "expense",
        expense_ledger_id: "l-rent",
      })
    );
  });

  it("a 422 detail shows inline under the form", async () => {
    vi.mocked(api.previewEntry).mockRejectedValue(
      new api.ApiError(
        "generic",
        422,
        "place_of_supply: party has no state code; pick intra or inter"
      )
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

describe("EntryBuilder — ＋ New ledger (FE4)", () => {
  const newLedgerButton = (slot: string) =>
    host.querySelector<HTMLButtonElement>(`[data-new-ledger="${slot}"]`)!;
  const dialog = () => host.querySelector('[role="dialog"]');
  async function submitDialog() {
    await act(async () => {
      dialog()!
        .querySelector("form")!
        .dispatchEvent(
          new Event("submit", { bubbles: true, cancelable: true })
        );
    });
    await flush();
  }

  it("creating a supplier sends C3 and selects the new ledger", async () => {
    const created = {
      ...ENTRY_LEDGERS[3],
      id: "l-new",
      name: "Nova Metals",
      party_id: "p-new",
    };
    vi.mocked(api.createLedger)
      .mockReset()
      .mockImplementation(async () => {
        // the server now lists it too
        vi.mocked(api.listLedgers).mockResolvedValue([
          ...ENTRY_LEDGERS,
          created,
        ]);
        return created;
      });
    await mount("purchase");
    act(() => newLedgerButton("party").click());
    expect(dialog()?.getAttribute("aria-label")).toBe("New supplier");
    await type("ledgerName", "  Nova Metals ");
    await type("gstin", "27aaaaa0000a1z2");
    await submitDialog();
    expect(api.createLedger).toHaveBeenCalledWith({
      kind: "supplier",
      name: "Nova Metals",
      gstin: "27AAAAA0000A1Z2",
    });
    expect(dialog()).toBeNull();
    expect(field<HTMLSelectElement>("party").value).toBe("l-new");
  });

  it("a 409 shows the server's message and keeps the dialog open", async () => {
    vi.mocked(api.createLedger)
      .mockReset()
      .mockRejectedValue(
        new api.ApiError(
          "x",
          409,
          "A ledger named HDFC Current A/c already exists"
        )
      );
    await mount("receipt");
    act(() => newLedgerButton("cashBank").click());
    expect(dialog()?.getAttribute("aria-label")).toBe("New bank account");
    await type("ledgerName", "hdfc current a/c");
    await submitDialog();
    expect(api.createLedger).toHaveBeenCalledWith({
      kind: "bank",
      name: "hdfc current a/c",
    });
    expect(dialog()).not.toBeNull();
    expect(dialog()!.querySelector('[role="alert"]')?.textContent).toBe(
      "A ledger named HDFC Current A/c already exists"
    );
  });

  it("an expense ledger offers only expense groups, never Purchase Accounts (K11)", async () => {
    vi.mocked(api.listAccountGroups)
      .mockReset()
      .mockResolvedValue(ACCOUNT_GROUPS);
    await mount("payment");
    await choose("payTo", "expense");
    act(() => newLedgerButton("expense").click());
    await flush();
    const groups = [...field<HTMLSelectElement>("groupId").options].map(
      (o) => o.textContent
    );
    expect(groups).toEqual([
      "Indirect Expenses (default)",
      "Indirect Expenses",
      "Direct Expenses",
    ]);
  });

  it("shows the heads-up note when the type has no parties yet", async () => {
    vi.mocked(api.listLedgers).mockResolvedValue(
      ENTRY_LEDGERS.filter((l) => l.kind !== "customer")
    );
    await mount("sales");
    expect(host.textContent).toContain("this business has no customers yet");
  });
});

describe("EntryBuilder — save actions (FE5)", () => {
  const ready = async () => {
    vi.mocked(api.previewEntry).mockResolvedValue(SALES_PREVIEW);
    await fillSales();
    await settlePreview();
  };
  const click = async (label: string) => {
    await act(async () => button(label)!.click());
    await flush();
  };

  it("a maker sees only Save draft, and it saves without posting", async () => {
    vi.mocked(api.createEntry).mockResolvedValue(ENTRY_DRAFT);
    await mount("sales");
    expect(button("Save draft")!.disabled).toBe(true); // nothing to save yet
    await ready();
    expect(button("Save & post")).toBeUndefined();
    expect(button("Save draft")!.disabled).toBe(false);
    await click("Save draft");
    expect(api.createEntry).toHaveBeenCalledTimes(1);
    expect(api.postVoucher).not.toHaveBeenCalled();
    expect(router.push).toHaveBeenCalledWith("/books/vouchers/v-new");
  });

  it("a checker sees both; Save & post creates then posts", async () => {
    auth.role = "finance_manager";
    vi.mocked(api.createEntry).mockResolvedValue(ENTRY_DRAFT);
    vi.mocked(api.postVoucher).mockResolvedValue({
      ...ENTRY_DRAFT,
      status: "posted",
      number: "SAL/0001",
    });
    await mount("sales");
    await ready();
    expect(button("Save draft")).toBeDefined();
    await click("Save & post");
    expect(api.postVoucher).toHaveBeenCalledWith("v-new");
    expect(router.push).toHaveBeenCalledWith("/books/vouchers/v-new");
  });

  it("both stay disabled while the preview is not balanced", async () => {
    auth.role = "finance_manager";
    vi.mocked(api.previewEntry).mockResolvedValue({
      ...SALES_PREVIEW,
      balanced: false,
    });
    await mount("sales");
    await fillSales();
    await settlePreview();
    expect(button("Save draft")!.disabled).toBe(true);
    expect(button("Save & post")!.disabled).toBe(true);
  });

  it("a refused post still lands on the saved draft and says why", async () => {
    auth.role = "finance_manager";
    vi.mocked(api.createEntry).mockResolvedValue(ENTRY_DRAFT);
    vi.mocked(api.postVoucher).mockRejectedValue(
      new api.ApiError("x", 409, "period 2026-12 is locked")
    );
    await mount("sales");
    await ready();
    await click("Save & post");
    expect(router.push).toHaveBeenCalledWith("/books/vouchers/v-new");
    expect(toast.error).toHaveBeenCalledWith(
      "Couldn't post this voucher: period 2026-12 is locked"
    );
  });

  it("a 422 on save stays on the form with the server's message", async () => {
    vi.mocked(api.createEntry).mockRejectedValue(
      new api.ApiError("x", 422, "date: outside FY 2026-27")
    );
    await mount("sales");
    await ready();
    await click("Save draft");
    expect(router.push).not.toHaveBeenCalled();
    expect(
      [...host.querySelectorAll('[role="alert"]')].map((a) => a.textContent)
    ).toContain("date: outside FY 2026-27");
  });
});

describe("EntryBuilder — cash controls (plan 0010 FE6)", () => {
  async function payRent(preview: EntryPreview) {
    vi.mocked(api.previewEntry).mockResolvedValue(preview);
    await mount("payment");
    await choose("payTo", "expense");
    await choose("expense", "l-rent");
    await choose("cashBank", "l-cash");
    await type("amount", "2500");
    await settlePreview();
  }
  const check = () => host.querySelector("[data-balance-check]");

  beforeEach(() => {
    auth.role = "finance_manager";
  });

  it("ok: a muted line with the server's balance after", async () => {
    await payRent(paymentWith(CASH_OK));
    expect(check()!.getAttribute("data-balance-check")).toBe("ok");
    expect(check()!.textContent).toBe("Cash after this: ₹47,500.00");
    expect(button("Save & post")!.disabled).toBe(false);
  });

  it("warn: the bank overdraft note, posting still allowed", async () => {
    await payRent(paymentWith(BANK_WARN));
    expect(check()!.getAttribute("data-balance-check")).toBe("warn");
    expect(check()!.textContent).toBe(BANK_WARN.message);
    expect(button("Save & post")!.disabled).toBe(false);
  });

  it("block: the red message; Save & post disabled, Save draft enabled", async () => {
    await payRent(paymentWith(K9_BLOCK));
    expect(check()!.getAttribute("data-balance-check")).toBe("block");
    expect(host.querySelector('[role="alert"]')!.textContent).toBe(
      K9_BLOCK.message
    );
    expect(button("Save & post")!.disabled).toBe(true);
    expect(button("Save draft")!.disabled).toBe(false);
  });

  it("Pay an expense offers only kind=expense (not purchase/sales nominals)", async () => {
    vi.mocked(api.listLedgers).mockResolvedValue([
      ...ENTRY_LEDGERS,
      {
        ...ENTRY_LEDGERS[4],
        id: "l-pur",
        name: "Purchase GST 18%",
        kind: "purchase",
        group_name: "Purchase Accounts",
      },
    ]);
    await mount("payment");
    await choose("payTo", "expense");
    const options = [...field<HTMLSelectElement>("expense").options].map(
      (o) => o.value
    );
    expect(options).toEqual(["", "l-rent"]);
  });
});
