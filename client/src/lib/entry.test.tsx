import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import * as api from "@/lib/api";
import { ApiError } from "@/lib/api/errors";
import type { EntryIntent } from "@/lib/api/types";
import { PREVIEW_DEBOUNCE_MS, useEntryPreview } from "@/lib/books-queries";
import {
  defaultEntryDate,
  emptyEntryForm,
  ledgersForSlot,
  saveEntry,
  toEntryIntent,
  toMoneyString,
  type EntryForm,
} from "@/lib/entry";
import {
  C1_CASH,
  ENTRY_DRAFT,
  ENTRY_LEDGERS,
  FY,
  SALES_PREVIEW,
} from "@/test/fixtures/entry";

vi.mock("@/lib/api", async (original) => ({
  ...(await original<typeof import("@/lib/api")>()),
  previewEntry: vi.fn(),
  createEntry: vi.fn(),
  postVoucher: vi.fn(),
}));
vi.mock("@/lib/auth/auth-context", () => ({
  useAuth: () => ({
    activeCompany: { id: "c1", name: "Co", role: "accountant" },
    activeOrg: null,
  }),
}));

(
  globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }
).IS_REACT_ACT_ENVIRONMENT = true;

const form = (patch: Partial<EntryForm>): EntryForm => ({
  ...emptyEntryForm("sales", "2026-04-30"),
  ...patch,
});

describe("toEntryIntent", () => {
  it("is null until the type's required fields are filled", () => {
    expect(toEntryIntent(form({}), "fy-1")).toBeNull();
    expect(toEntryIntent(form({ partyLedgerId: "l-acme" }), "fy-1")).toBeNull();
    expect(
      toEntryIntent(
        form({ partyLedgerId: "l-acme", taxableValue: "0" }),
        "fy-1"
      )
    ).toBeNull();
    expect(
      toEntryIntent(
        form({ partyLedgerId: "l-acme", taxableValue: "100" }),
        null
      )
    ).toBeNull();
    expect(
      toEntryIntent(
        form({ type: "receipt", partyLedgerId: "l-acme", amount: "5" }),
        "fy-1"
      )
    ).toBeNull(); // no cash/bank
    expect(
      toEntryIntent(
        form({
          type: "payment",
          payTo: "expense",
          partyLedgerId: "l-sun",
          amount: "5",
          cashBankLedgerId: "l-cash",
        }),
        "fy-1"
      )
    ).toBeNull(); // paying an expense needs the expense ledger
  });

  it("sends only the fields of its type, money as 2-dp strings", () => {
    expect(
      toEntryIntent(
        form({
          partyLedgerId: "l-acme",
          taxableValue: "10000",
          placeOfSupply: "inter",
          amount: "9",
          narration: "  ",
        }),
        "fy-1"
      )
    ).toEqual({
      type: "sales",
      fy_id: "fy-1",
      date: "2026-04-30",
      party_ledger_id: "l-acme",
      taxable_value: "10000.00",
      gst_rate: "18",
      place_of_supply: "inter",
    });
    expect(
      toEntryIntent(
        form({
          type: "payment",
          payTo: "expense",
          expenseLedgerId: "l-rent",
          partyLedgerId: "l-sun",
          amount: "2500.5",
          cashBankLedgerId: "l-cash",
          narration: "April rent",
        }),
        "fy-1"
      )
    ).toEqual({
      type: "payment",
      fy_id: "fy-1",
      date: "2026-04-30",
      narration: "April rent",
      amount: "2500.50",
      cash_bank_ledger_id: "l-cash",
      pay_to: "expense",
      expense_ledger_id: "l-rent",
    });
  });

  it("formats typed money without arithmetic", () => {
    expect(toMoneyString("999.99")).toBe("999.99");
    expect(toMoneyString("1,180")).toBe("1180.00");
    expect(toMoneyString("007.5")).toBe("7.50");
    expect(toMoneyString("0.00")).toBeNull();
    expect(toMoneyString("1.234")).toBeNull();
    expect(toMoneyString("-5")).toBeNull();
  });

  it("party pickers leave out the control ledgers (no party behind them)", () => {
    const control = (id: string, name: string, kind: "customer" | "supplier") => ({
      ...C1_CASH, id, name, kind, code: id, is_system: true, party_id: null,
    });
    const all = [
      ...ENTRY_LEDGERS,
      control("SUNDRY_DEBTORS", "Sundry Debtors", "customer"),
      control("SUNDRY_CREDITORS", "Sundry Creditors", "supplier"),
    ];
    for (const type of ["sales", "receipt"] as const)
      expect(ledgersForSlot(all, type, "party").map((l) => l.id)).toEqual(["l-acme"]);
    for (const type of ["purchase", "payment"] as const)
      expect(ledgersForSlot(all, type, "party").map((l) => l.id)).toEqual(["l-sun"]);
  });

  it("pickers filter by kind; the date is clamped into the FY", () => {
    expect(
      ledgersForSlot(ENTRY_LEDGERS, "receipt", "party").map((l) => l.id)
    ).toEqual(["l-acme"]);
    expect(
      ledgersForSlot(ENTRY_LEDGERS, "payment", "party").map((l) => l.id)
    ).toEqual(["l-sun"]);
    expect(
      ledgersForSlot(ENTRY_LEDGERS, "payment", "cashBank").map((l) => l.id)
    ).toEqual(["l-cash", "l-hdfc"]);
    expect(defaultEntryDate(FY, "2026-12-01")).toBe("2026-12-01");
    expect(defaultEntryDate(FY, "2027-06-01")).toBe("2027-03-31");
    expect(defaultEntryDate(FY, "2025-06-01")).toBe("2026-04-01");
  });
});

const INTENT: EntryIntent = toEntryIntent(
  form({
    partyLedgerId: "l-acme",
    taxableValue: "10000",
    placeOfSupply: "inter",
  }),
  "fy-1"
)!;

describe("saveEntry (save → post sequencing)", () => {
  beforeEach(() => {
    vi.mocked(api.createEntry).mockReset().mockResolvedValue(ENTRY_DRAFT);
    vi.mocked(api.postVoucher).mockReset();
  });

  it("Save draft never posts", async () => {
    const out = await saveEntry(INTENT, "draft", "finance_manager");
    expect(out).toEqual({ kind: "saved", voucher: ENTRY_DRAFT, posted: false });
    expect(api.postVoucher).not.toHaveBeenCalled();
  });

  it("a maker without vouchers:post never posts, even if asked", async () => {
    await saveEntry(INTENT, "post", "accountant");
    expect(api.postVoucher).not.toHaveBeenCalled();
  });

  it("a checker's Save & post creates the draft first, then posts it", async () => {
    const posted = {
      ...ENTRY_DRAFT,
      status: "posted" as const,
      number: "SAL/0001",
    };
    vi.mocked(api.postVoucher).mockResolvedValue(posted);
    const out = await saveEntry(INTENT, "post", "finance_manager");
    expect(api.createEntry).toHaveBeenCalledWith(INTENT);
    expect(api.postVoucher).toHaveBeenCalledWith("v-new");
    expect(vi.mocked(api.createEntry).mock.invocationCallOrder[0]).toBeLessThan(
      vi.mocked(api.postVoucher).mock.invocationCallOrder[0]
    );
    expect(out).toEqual({ kind: "saved", voucher: posted, posted: true });
  });

  it("a refused post still returns the saved draft with the reason", async () => {
    vi.mocked(api.postVoucher).mockRejectedValue(
      new ApiError("x", 409, "period 2026-04 is locked")
    );
    const out = await saveEntry(INTENT, "post", "finance_manager");
    expect(out).toEqual({
      kind: "saved",
      voucher: ENTRY_DRAFT,
      posted: false,
      postError: "Couldn't post this voucher: period 2026-04 is locked",
    });
  });

  it("a 422 on create is a refusal with the server's message", async () => {
    vi.mocked(api.createEntry).mockRejectedValue(
      new ApiError("generic", 422, "date: 2028-01-01 is outside FY 2026-27")
    );
    expect(await saveEntry(INTENT, "post", "finance_manager")).toEqual({
      kind: "refused",
      message: "date: 2028-01-01 is outside FY 2026-27",
    });
    expect(api.postVoucher).not.toHaveBeenCalled();
  });
});

describe("useEntryPreview", () => {
  let root: Root;
  let host: HTMLDivElement;
  let latest: ReturnType<typeof useEntryPreview>;

  function Probe({ intent }: { intent: EntryIntent | null }) {
    latest = useEntryPreview(intent);
    return null;
  }
  const settle = () =>
    act(async () => {
      await vi.advanceTimersByTimeAsync(50);
    });
  const client = () =>
    new QueryClient({ defaultOptions: { queries: { retry: false } } });

  beforeEach(() => {
    vi.useFakeTimers();
    vi.mocked(api.previewEntry).mockReset().mockResolvedValue(SALES_PREVIEW);
    host = document.createElement("div");
    root = createRoot(host);
  });
  afterEach(() => {
    act(() => root.unmount());
    vi.useRealTimers();
  });

  it("an incomplete intent sends no request", async () => {
    const qc = client();
    act(() =>
      root.render(
        <QueryClientProvider client={qc}>
          <Probe intent={null} />
        </QueryClientProvider>
      )
    );
    await act(async () => {
      await vi.advanceTimersByTimeAsync(PREVIEW_DEBOUNCE_MS * 3);
    });
    expect(api.previewEntry).not.toHaveBeenCalled();
    expect(latest.data).toBeUndefined();
  });

  it("debounces: one request after typing stops, with the latest intent", async () => {
    const qc = client();
    const render = (intent: EntryIntent) =>
      act(() =>
        root.render(
          <QueryClientProvider client={qc}>
            <Probe intent={intent} />
          </QueryClientProvider>
        )
      );
    render({ ...INTENT, taxable_value: "1.00" });
    await act(async () => {
      await vi.advanceTimersByTimeAsync(100);
    });
    render({ ...INTENT, taxable_value: "10.00" });
    await act(async () => {
      await vi.advanceTimersByTimeAsync(100);
    });
    render(INTENT);
    expect(latest.settling).toBe(true);
    await act(async () => {
      await vi.advanceTimersByTimeAsync(PREVIEW_DEBOUNCE_MS + 10);
    });
    await settle();
    expect(api.previewEntry).toHaveBeenCalledTimes(1);
    expect(api.previewEntry).toHaveBeenCalledWith(INTENT);
    expect(latest.data).toEqual({ kind: "preview", preview: SALES_PREVIEW });
    expect(latest.settling).toBe(false);
  });

  it("a 422 is returned as an inline refusal", async () => {
    vi.mocked(api.previewEntry).mockRejectedValue(
      new ApiError("generic", 422, "gst_rate: 7 is not an allowed rate")
    );
    const qc = client();
    act(() =>
      root.render(
        <QueryClientProvider client={qc}>
          <Probe intent={INTENT} />
        </QueryClientProvider>
      )
    );
    await act(async () => {
      await vi.advanceTimersByTimeAsync(PREVIEW_DEBOUNCE_MS + 10);
    });
    await settle();
    expect(latest.data).toEqual({
      kind: "refused",
      message: "gst_rate: 7 is not an allowed rate",
    });
  });
});
