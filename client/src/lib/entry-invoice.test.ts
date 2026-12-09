import { describe, expect, it } from "vitest";

import type { PartyRow } from "@/lib/api/types";
import {
  emptyEntryForm,
  INVOICE_REQUIRED_MESSAGE,
  invoiceFieldProblem,
  isRegularSupplier,
  postRequirement,
  toEntryIntent,
  type EntryForm,
} from "@/lib/entry";
import { M2_ACME } from "@/test/fixtures/masters";

const REGULAR: PartyRow = {
  ...M2_ACME,
  ledger_id: "l-sun",
  gstin: "21ABCDE1234F1Z5",
  registration_type: "Regular",
};
const UNREG: PartyRow = { ...REGULAR, gstin: null, registration_type: "Unregistered" };
const COMPOSITION: PartyRow = { ...REGULAR, registration_type: "Composition" };

const purchase = (over: Partial<EntryForm> = {}): EntryForm => ({
  ...emptyEntryForm("purchase", "2026-12-01"),
  partyLedgerId: "l-sun",
  taxableValue: "1000",
  ...over,
});

describe("postRequirement (plan 0018 A6, reading 3)", () => {
  it("a Regular supplier needs invoice no. AND date to post", () => {
    expect(postRequirement(purchase(), REGULAR)).toBe(INVOICE_REQUIRED_MESSAGE);
    expect(postRequirement(purchase({ partyInvoiceNo: "A/1" }), REGULAR)).toBe(
      INVOICE_REQUIRED_MESSAGE
    );
    expect(
      postRequirement(purchase({ partyInvoiceDate: "2026-11-30" }), REGULAR)
    ).toBe(INVOICE_REQUIRED_MESSAGE);
    expect(
      postRequirement(
        purchase({ partyInvoiceNo: " A/1 ", partyInvoiceDate: "2026-11-30" }),
        REGULAR
      )
    ).toBeNull();
    expect(postRequirement(purchase({ partyInvoiceNo: "   " }), REGULAR)).toBe(
      INVOICE_REQUIRED_MESSAGE
    );
  });

  it("is not required for unregistered / composition suppliers, sales, or an unknown party", () => {
    expect(postRequirement(purchase(), UNREG)).toBeNull();
    expect(postRequirement(purchase(), COMPOSITION)).toBeNull();
    expect(postRequirement(purchase(), undefined)).toBeNull();
    expect(
      postRequirement({ ...purchase(), type: "sales" }, REGULAR)
    ).toBeNull();
    expect(isRegularSupplier(REGULAR)).toBe(true);
    expect(isRegularSupplier({ ...REGULAR, gstin: null })).toBe(false);
  });
});

describe("toEntryIntent — invoice fields (A-C1)", () => {
  it("purchase carries the supplier invoice no. and date, trimmed, only when typed", () => {
    expect(toEntryIntent(purchase(), "fy-1")).not.toHaveProperty("party_invoice_no");
    const i = toEntryIntent(
      purchase({ partyInvoiceNo: " AT/001 ", partyInvoiceDate: "2026-11-30" }),
      "fy-1"
    )!;
    expect(i.party_invoice_no).toBe("AT/001");
    expect(i.party_invoice_date).toBe("2026-11-30");
    expect(i).not.toHaveProperty("external_invoice_no");
  });

  it("sales carries only the optional external invoice no.", () => {
    const sales = { ...emptyEntryForm("sales", "2026-12-01"), partyLedgerId: "l-acme", taxableValue: "10" };
    expect(toEntryIntent(sales, "fy-1")).not.toHaveProperty("external_invoice_no");
    const i = toEntryIntent(
      { ...sales, externalInvoiceNo: "EXT-9", partyInvoiceNo: "ignored" },
      "fy-1"
    )!;
    expect(i.external_invoice_no).toBe("EXT-9");
    expect(i).not.toHaveProperty("party_invoice_no");
  });

  it("a missing invoice no. never blocks the intent (draft save is allowed)", () => {
    expect(toEntryIntent(purchase(), "fy-1")).not.toBeNull();
  });

  it("receipts/payments never carry invoice fields", () => {
    const r = {
      ...emptyEntryForm("receipt", "2026-12-01"),
      partyLedgerId: "l-acme",
      cashBankLedgerId: "l-cash",
      amount: "5",
      partyInvoiceNo: "X",
      externalInvoiceNo: "Y",
    };
    const i = toEntryIntent(r, "fy-1")!;
    expect(i).not.toHaveProperty("party_invoice_no");
    expect(i).not.toHaveProperty("external_invoice_no");
  });

  it("flags an over-long number or an invoice date after the entry date", () => {
    expect(invoiceFieldProblem(purchase({ partyInvoiceNo: "x".repeat(33) }))).toMatch(/32/);
    expect(
      invoiceFieldProblem(purchase({ partyInvoiceDate: "2026-12-02" }))
    ).toMatch(/after the entry date/);
    expect(invoiceFieldProblem(purchase({ partyInvoiceDate: "2026-12-01" }))).toBeNull();
    expect(
      toEntryIntent(purchase({ partyInvoiceNo: "x".repeat(33) }), "fy-1")
    ).toBeNull();
  });
});
