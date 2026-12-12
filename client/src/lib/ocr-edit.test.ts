import { describe, expect, it } from "vitest";

import {
  addLine,
  applyQtyRate,
  canEditReading,
  invoiceForRecompute,
  removeLine,
  formFromInvoice,
  multiplyDecimal,
  canPreviewTax,
  isDirty,
  reviewedInvoice,
  saveFailure,
  validateForm,
  withServerTax,
} from "./ocr-edit";
import { ApiError } from "@/lib/api/errors";
import type { LineItem } from "@/lib/api/types";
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

  it("keeps the printed round-off in the total (D-012, sales 1.pdf)", () => {
    const sales = storedInvoice({
      direction: "sale",
      taxable_total: 2280,
      tax: { cgst: 205.2, sgst: 205.2, igst: 0, cess: 0, round_off: -0.4 },
      invoice_total: 2690,
    });
    const loaded = formFromInvoice(sales);
    const edited = { ...loaded, direction: "purchase" as const };
    // /recompute answers with the same tax and round-off
    const next = withServerTax(edited, { ...sales, direction: "purchase" });
    expect(next.total).toBe("2690.00"); // not 2690.40
    // the total is the printed one, so it is left as stored
    expect(reviewedInvoice(sales, loaded, next)).not.toHaveProperty(
      "invoice_total"
    );
  });

  it("adds nothing to the total for a zero round-off", () => {
    expect(withServerTax(initial, stored).total).toBe("1180.00");
  });

  it("previews against the printed total, not the last preview's (D-012)", () => {
    const printed = storedInvoice({ invoice_total: 1179.6 });
    const loaded = formFromInvoice(printed);
    const previewed = { ...loaded, total: "590.00" };
    expect(
      invoiceForRecompute(printed, loaded, previewed).invoice_total
    ).toBe(1179.6);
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
    // a rejected duplicate is fixed and re-checked through the same save
    expect(
      canEditReading(
        documentDetail({ ...withReading, status: "rejected_duplicate" })
      )
    ).toBe(true);
    for (const status of ["bridged", "failed", "queued"])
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

describe("FE3b additions", () => {
  const stored = storedInvoice();
  const initial = formFromInvoice(stored);

  it("sends a blanked field as an empty string (null means unchanged)", () => {
    expect(
      reviewedInvoice(stored, initial, {
        ...initial,
        party_gstin: "",
        invoice_number: "  ",
      })
    ).toEqual({ party_gstin: "", invoice_number: "" });
  });

  it("edits the GST rate per line and sends it with the line", () => {
    expect(initial.lines[0].gst_rate).toBe("18");
    const edit = reviewedInvoice(stored, initial, {
      ...initial,
      lines: [{ ...initial.lines[0], gst_rate: "5" }],
    });
    expect(edit.items![0].gst_rate).toBe(5);
    expect(
      validateForm(
        { ...initial, lines: [{ ...initial.lines[0], gst_rate: "180" }] },
        initial
      )
    ).toHaveProperty("gst-0");
  });

  it("previews tax only from readable numbers, and tracks unsaved changes", () => {
    expect(canPreviewTax(initial)).toBe(true);
    expect(
      canPreviewTax({ ...initial, lines: [{ ...initial.lines[0], rate: "1." }] })
    ).toBe(false);
    expect(isDirty([initial], [initial])).toBe(false);
    expect(isDirty([{ ...initial, party_name: "X" }], [initial])).toBe(true);
  });

  it("reads the coded save refusals, and falls back to the message", () => {
    expect(
      saveFailure(
        new ApiError("x", 409, {
          code: "duplicate",
          message: "m",
          original: { id: "d0", filename: "first.pdf", status: "extracted" },
        })
      )
    ).toEqual({
      kind: "duplicate",
      original: { id: "d0", filename: "first.pdf" },
    });
    expect(
      saveFailure(
        new ApiError("x", 422, { code: "identity_required", message: "Enter it" })
      )
    ).toEqual({ kind: "identity_required", message: "Enter it" });
    expect(
      saveFailure(new ApiError("cannot be reviewed", 409, "cannot be reviewed"))
    ).toEqual({ kind: "other", message: "cannot be reviewed" });
    expect(saveFailure(new Error("boom")).kind).toBe("other");
  });
});

describe("adding and removing lines (plan 0019 RL1)", () => {
  const line = storedInvoice().items[0];
  const three = storedInvoice({
    items: ["Rod", "Pipe", "Sheet"].map((description, i) => ({
      ...line,
      description,
      unit: ["Kg", "Mtr", "Nos"][i],
      disc_pct: i,
    })),
    taxable_total: 3000,
  });
  const loaded = formFromInvoice(three);
  const extras = (items: LineItem[] | undefined) =>
    items!.map((i) => [i.description, i.unit, i.disc_pct]);

  it("sends lines added to a reading that had none", () => {
    const none = storedInvoice({ items: [], taxable_total: 0 });
    const initial = formFromInvoice(none);
    let form = addLine(addLine(initial));
    form = applyQtyRate({
      ...form,
      lines: form.lines.map((l) => ({
        ...l,
        quantity: "2",
        rate: "50",
        gst_rate: "18",
      })),
    });
    const edit = reviewedInvoice(none, initial, form);
    expect(edit.items).toHaveLength(3);
    expect(edit.items!.map((i) => i.taxable_value)).toEqual([100, 100, 100]);
    expect(edit).not.toHaveProperty("taxable_total");
  });

  it("keeps each line's own stored fields after a removal", () => {
    const form = removeLine(loaded, 1);
    expect(form.taxable).toBe("2000.00");
    expect(extras(reviewedInvoice(three, loaded, form).items)).toEqual([
      ["Rod", "Kg", 0],
      ["Sheet", "Nos", 2],
    ]);
  });

  it("sends the list when only the last line is removed", () => {
    const edit = reviewedInvoice(three, loaded, removeLine(loaded, 2));
    expect(extras(edit.items)).toEqual([
      ["Rod", "Kg", 0],
      ["Pipe", "Mtr", 1],
    ]);
  });

  it("keeps the only line's taxable value when a second is added", () => {
    const one = formFromInvoice(storedInvoice());
    expect(addLine(one).lines.map((l) => l.taxable_value)).toEqual([
      "1000",
      "",
    ]);
  });

  it("sends no items for no change, an empty added line included", () => {
    expect(reviewedInvoice(three, loaded, loaded)).toEqual({});
    expect(reviewedInvoice(three, loaded, addLine(loaded))).toEqual({});
    const one = storedInvoice();
    const single = formFromInvoice(one);
    expect(reviewedInvoice(one, single, addLine(single))).toEqual({});
    expect(removeLine(single, 0)).toBe(single);
  });
});
