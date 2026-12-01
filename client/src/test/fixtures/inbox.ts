/** A one-invoice document as GET /documents/{id} returns it. */
import type {
  DocumentDetail,
  DocumentInvoice,
  Invoice,
} from "@/lib/api/types";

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
  matched_party: null,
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
  stale: false,
  invoices: [documentInvoice()],
  stock_masters: "deferred",
  duplicate: null,
  ...over,
});

/** A full stored reading (`extraction.invoices[n]`), matching documentInvoice. */
export const storedInvoice = (over: Partial<Invoice> = {}): Invoice => ({
  source_file: "a-1.pdf",
  ocr_engine: "gemini",
  raw_text: "",
  source: "invoice",
  direction: "purchase",
  nature_of_transaction: "intra-state",
  accounting_classification: "Purchase GST 18%",
  entry_mode: "item",
  party_name: "Acme Traders",
  party_gstin: "29ABCDE1234F1Z5",
  party_state_code: "29",
  party_state: "Karnataka",
  party_address: "",
  party_pincode: "",
  party_registration_type: "Regular",
  invoice_number: "A-1",
  invoice_date: "2026-11-05",
  invoice_date_display: "05-Nov-2026",
  place_of_supply: "Karnataka",
  place_of_supply_code: "29",
  items: [
    {
      description: "Steel rod",
      hsn_sac: "7214",
      quantity: 10,
      unit: "Nos",
      rate: 100,
      disc_pct: null,
      taxable_value: 1000,
      gst_rate: 18,
      amount: 1000,
      ledger: "Purchase GST 18%",
    },
  ],
  taxable_total: 1000,
  tax: { cgst: 90, sgst: 90, igst: 0, cess: 0, round_off: 0 },
  printed_tax: null,
  invoice_total: 1180,
  dominant_gst_rate: 18,
  journal: [],
  itc_eligible: true,
  itc_remarks: "",
  assumptions: [],
  exceptions: [],
  ...over,
});
