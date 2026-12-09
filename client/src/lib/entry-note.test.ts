import { describe, expect, it } from "vitest";

import type { NoteBalance, Voucher } from "@/lib/api/types";
import {
  emptyEntryForm,
  noteFieldProblem,
  toEntryIntent,
  type EntryForm,
} from "@/lib/entry";
import {
  applyOriginal,
  hasBalance,
  noteTypeLabel,
  originalCandidates,
} from "@/lib/entry-note";
import { ENTRY_LEDGERS } from "@/test/fixtures/entry";

const base = (over: Partial<EntryForm> = {}): EntryForm => ({
  ...emptyEntryForm("credit_note", "2026-12-01"),
  partyLedgerId: "l-acme",
  taxableValue: "1000",
  noteReason: "price_change",
  originalInvoiceNo: "INV-1",
  originalInvoiceDate: "2026-11-01",
  ...over,
});

describe("noteFieldProblem", () => {
  it("needs the original no. AND date when not linked", () => {
    expect(noteFieldProblem(base())).toBeNull();
    expect(noteFieldProblem(base({ originalInvoiceNo: "" }))).toMatch(/original invoice/i);
    expect(noteFieldProblem(base({ originalInvoiceDate: "" }))).toMatch(/original invoice/i);
    expect(noteFieldProblem(base({ originalInvoiceNo: "x".repeat(33) }))).toMatch(/at most 32/);
  });
  it("ignores the typed original once linked", () => {
    expect(
      noteFieldProblem(base({ againstVoucherId: "v1", originalInvoiceNo: "", originalInvoiceDate: "" }))
    ).toBeNull();
  });
  it("needs a reason, and items only for Return", () => {
    expect(noteFieldProblem(base({ noteReason: "" }))).toMatch(/reason/i);
    expect(noteFieldProblem(base({ mode: "items" }))).toMatch(/only be returned/);
    expect(noteFieldProblem(base({ mode: "items", noteReason: "return" }))).toBeNull();
  });
  it("rejects an original dated after the note", () => {
    expect(noteFieldProblem(base({ originalInvoiceDate: "2026-12-02" }))).toMatch(/before/);
  });
  it("checks a debit note's supplier credit note date, never requires it", () => {
    const dn = base({ type: "debit_note" });
    expect(noteFieldProblem(dn)).toBeNull();
    expect(noteFieldProblem({ ...dn, partyInvoiceDate: "2026-12-05" })).toMatch(/after the entry date/);
  });
  it("is silent for non-note types", () => {
    expect(noteFieldProblem(emptyEntryForm("sales", "2026-12-01"))).toBeNull();
  });
});

describe("toEntryIntent — notes", () => {
  it("typed original → original_invoice_no/date + place_of_supply, no against id", () => {
    expect(toEntryIntent(base(), "fy-1")).toEqual({
      type: "credit_note",
      fy_id: "fy-1",
      date: "2026-12-01",
      party_ledger_id: "l-acme",
      note_reason: "price_change",
      original_invoice_no: "INV-1",
      original_invoice_date: "2026-11-01",
      place_of_supply: "auto",
      taxable_value: "1000.00",
      gst_rate: "18",
    });
  });
  it("linked → against_voucher_id only", () => {
    const i = toEntryIntent(base({ againstVoucherId: "v1" }), "fy-1")!;
    expect(i.against_voucher_id).toBe("v1");
    expect(i).not.toHaveProperty("original_invoice_no");
    expect(i).not.toHaveProperty("place_of_supply");
  });
  it("is null while a rule is unmet", () => {
    expect(toEntryIntent(base({ noteReason: "" }), "fy-1")).toBeNull();
    expect(toEntryIntent(base({ originalInvoiceNo: "" }), "fy-1")).toBeNull();
    expect(toEntryIntent(base({ taxableValue: "" }), "fy-1")).toBeNull();
    expect(toEntryIntent(base({ mode: "items" }), "fy-1")).toBeNull();
  });
  it("debit note carries the optional supplier credit note no./date only when typed", () => {
    const dn = base({ type: "debit_note", partyLedgerId: "l-sun" });
    expect(toEntryIntent(dn, "fy-1")).not.toHaveProperty("party_invoice_no");
    expect(
      toEntryIntent({ ...dn, partyInvoiceNo: " SCN-1 ", partyInvoiceDate: "2026-11-30" }, "fy-1")
    ).toMatchObject({ party_invoice_no: "SCN-1", party_invoice_date: "2026-11-30" });
    // a credit note never sends them
    expect(
      toEntryIntent(base({ partyInvoiceNo: "x", partyInvoiceDate: "2026-11-30" }), "fy-1")
    ).not.toHaveProperty("party_invoice_no");
  });
});

const BAL: NoteBalance = {
  by_rate: [
    { gst_rate: "5", taxable: "0.00", igst: "0.00", cgst: "0.00", sgst: "0.00" },
    { gst_rate: "18", taxable: "300.00", igst: "0.00", cgst: "27.00", sgst: "27.00" },
  ],
  items: [
    { stock_item_id: "si-a", name: "A", qty: "2.000" },
    { stock_item_id: "si-b", name: "B", qty: "0.000" },
  ],
};
const SALE = {
  id: "v-s",
  voucher_type_id: "vt-s",
  status: "posted",
  date: "2026-11-01",
  number: "S1",
  lines: [{ ledger_id: "l-acme" }],
  items: [
    { stock_item_id: "si-a", qty: "5", rate: "10.00", gst_rate: "18", is_contra: false },
    { stock_item_id: "si-b", qty: "1", rate: "20.00", gst_rate: "5", is_contra: false },
  ],
  note_balance: BAL,
} as unknown as Voucher;

describe("applyOriginal", () => {
  it("amount mode: the first rate with something left", () => {
    const f = applyOriginal(base({ noteReason: "price_change" }), SALE, ENTRY_LEDGERS, true);
    expect(f).toMatchObject({
      againstVoucherId: "v-s",
      mode: "amount",
      taxableValue: "300.00",
      gstRate: "18",
      originalInvoiceNo: "",
      originalInvoiceDate: "",
    });
  });
  it("Return with stock on: the remaining items only, at the original's rate", () => {
    const f = applyOriginal(base({ noteReason: "return" }), SALE, ENTRY_LEDGERS, true);
    expect(f.mode).toBe("items");
    expect(f.items.map((r) => [r.stockItemId, r.qty, r.rate, r.gstRate])).toEqual([
      ["si-a", "2.000", "10.00", "18"],
    ]);
  });
  it("Return with stock off stays amount-only; party is taken from the original", () => {
    const f = applyOriginal(
      base({ noteReason: "return", partyLedgerId: "" }),
      SALE,
      ENTRY_LEDGERS,
      false
    );
    expect(f.mode).toBe("amount");
    expect(f.partyLedgerId).toBe("l-acme");
  });
});

describe("helpers", () => {
  it("originalCandidates: posted, right type, on the party's ledger", () => {
    const types = new Map([["vt-s", "SALES"], ["vt-p", "PURCHASE"]]);
    const vs = [
      SALE,
      { ...SALE, id: "draft", status: "draft" },
      { ...SALE, id: "purch", voucher_type_id: "vt-p" },
      { ...SALE, id: "other", lines: [{ ledger_id: "l-x" }] },
    ] as unknown as Voucher[];
    expect(originalCandidates(vs, types, "credit_note", "l-acme").map((v) => v.id)).toEqual(["v-s"]);
    expect(originalCandidates(vs, types, "debit_note", "l-acme").map((v) => v.id)).toEqual(["purch"]);
    expect(originalCandidates(vs, types, "credit_note", "")).toEqual([]);
  });
  it("hasBalance / noteTypeLabel", () => {
    expect(hasBalance(BAL)).toBe(true);
    expect(hasBalance({ by_rate: [BAL.by_rate[0]], items: [BAL.items[1]] })).toBe(false);
    expect(hasBalance(null)).toBe(false);
    expect(noteTypeLabel("CREDIT_NOTE")).toBe("Credit note");
    expect(noteTypeLabel("Debit Note")).toBe("Debit note");
    expect(noteTypeLabel("Sales")).toBe("Sales");
  });
});
