/** A one-invoice document as GET /documents/{id} returns it. */
import type { DocumentDetail, DocumentInvoice } from "@/lib/api/types";

export const documentInvoice = (
  over: Partial<DocumentInvoice> = {}
): DocumentInvoice => ({
  invoice_index: 0,
  direction: "purchase",
  party_name: "Acme Traders",
  party_gstin: "29ABCDE1234F1Z5",
  invoice_number: "A-1",
  invoice_date: "2026-11-05",
  taxable_total: 1000,
  invoice_total: 1180,
  cgst: 90,
  sgst: 90,
  igst: 0,
  cess: 0,
  round_off: 0,
  items: [
    {
      description: "Steel rod",
      hsn_sac: "7214",
      quantity: 10,
      unit: "Nos",
      rate: 100,
      taxable_value: 1000,
      gst_rate: 18,
    },
  ],
  party_gstin_known: true,
  party_is_new: false,
  ...over,
});

export const documentDetail = (
  over: Partial<DocumentDetail> = {}
): DocumentDetail => ({
  id: "d1",
  filename: "a-1.pdf",
  kind: "invoice",
  status: "extracted",
  created_at: null,
  confidence: null,
  vouchers: [],
  extraction: { invoices: [] },
  discarded_at: null,
  invoices: [documentInvoice()],
  stock_masters: "deferred",
  duplicate: null,
  ...over,
});
