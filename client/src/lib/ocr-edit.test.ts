import { describe, expect, it } from "vitest";

import {
  applyQtyRate,
  canEditReading,
  formFromInvoice,
  multiplyDecimal,
  reviewedInvoice,
  validateForm,
  withServerTax,
} from "./ocr-edit";
import { documentDetail, storedInvoice } from "@/test/fixtures/inbox";

describe("multiplyDecimal", () => {
  it("is exact and rounds half-up to paise", () => {
    expect(multiplyDecimal("12.5", "100")).toBe("1250.00");
    expect(multiplyDecimal("3", "0.1")).toBe("0.30"); // 0.30000000000000004 as floats
    expect(multiplyDecimal("1.005", "1")).toBe("1.01");
    expect(multiplyDecimal("2.5", "3.333")).toBe("8.33");
    expect(multiplyDecimal("", "5")).toBeNull();
    expect(multiplyDecimal("abc", "5")).toBeNull();
  });
});

describe("the Edit-OCR form", () => {
  const stored = storedInvoice();
  const initial = formFromInvoice(stored);

  it("reads every field from the stored reading", () => {
    expect(initial).toMatchObject({
      direction: "purchase",
      invoice_number: "A-1",
      party_gstin: "29ABCDE1234F1Z5",
      invoice_date: "2026-11-05",
      lines: [
        {
          description: "Steel rod",
          hsn_sac: "7214",
          quantity: "10",
          rate: "100",
          taxable_value: "1000",
        },
      ],
      taxable: "1000",
      cgst: "90",
      sgst: "90",
      igst: "0",
      total: "1180",
    });
  });

  it("sends only what changed, and never tax or the journal", () => {
    expect(reviewedInvoice(stored, initial, initial)).toEqual({});
    const edit = reviewedInvoice(stored, initial, {
      ...initial,
      party_name: "Acme Traders Pvt Ltd ",
      cgst: "1",
    });
    expect(edit).toEqual({ party_name: "Acme Traders Pvt Ltd" });
  });

  it("sends lines whole, keeping each stored line's unit and rate", () => {
    const edit = reviewedInvoice(stored, initial, {
      ...initial,
      lines: [{ ...initial.lines[0], quantity: "12" }],
      taxable: "1200",
    });
    expect(edit.items).toEqual([
      {
        description: "Steel rod",
        hsn_sac: "7214",
        quantity: 12,
        unit: "Nos",
        rate: 100,
        disc_pct: null,
        taxable_value: 1200,
        gst_rate: 18,
        amount: 1000,
      },
    ]);
    expect(edit).not.toHaveProperty("taxable_total");
  });

  it("works out taxable from qty × rate and the total from the server's tax", () => {
    const next = applyQtyRate({
      ...initial,
      lines: [{ ...initial.lines[0], quantity: "12.5" }],
    });
    expect(next.taxable).toBe("1250.00");
    const withTax = withServerTax(
      next,
      storedInvoice({
        taxable_total: 1250,
        items: [{ ...stored.items[0], quantity: 12.5, taxable_value: 1250 }],
        tax: { cgst: 112.5, sgst: 112.5, igst: 0, cess: 0, round_off: 0 },
      })
    );
    expect(withTax).toMatchObject({
      taxable: "1250",
      cgst: "112.5",
      sgst: "112.5",
      total: "1475.00",
    });
  });

  it("flags unreadable numbers before saving", () => {
    const errors = validateForm(
      {
        ...initial,
        lines: [{ ...initial.lines[0], quantity: "ten" }],
        total: "1,180",
        party_gstin: "29ABC",
      },
      initial
    );
    expect(Object.keys(errors).sort()).toEqual([
      "party_gstin",
      "quantity-0",
      "total",
    ]);
    expect(validateForm(initial, initial)).toEqual({});
  });

  it("is offered only for open invoice readings", () => {
    const withReading = { extraction: { invoices: [stored] } };
    expect(canEditReading(documentDetail(withReading))).toBe(true);
    expect(
      canEditReading(documentDetail({ ...withReading, status: "reviewed" }))
    ).toBe(true);
    for (const status of ["bridged", "failed", "rejected_duplicate", "queued"])
      expect(
        canEditReading(
          documentDetail({ ...withReading, status } as Parameters<
            typeof documentDetail
          >[0])
        )
      ).toBe(false);
    expect(canEditReading(documentDetail({ ...withReading, kind: "gstr2a" })))
      .toBe(false);
    expect(canEditReading(documentDetail())).toBe(false); // no reading
  });
});
