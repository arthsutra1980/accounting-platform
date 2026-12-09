/** Plan 0018 Phase C (frozen contract v1) — hand-computed example data. */
import type {
  Gstr1,
  Gstr3b,
  GstException,
  GstPeriods,
  Register,
} from "@/lib/api";

export const MONTHLY: GstPeriods = {
  frequency: "monthly",
  periods: [
    { key: "2026-04", label: "April 2026", from: "2026-04-01", to: "2026-04-30" },
    { key: "2026-05", label: "May 2026", from: "2026-05-01", to: "2026-05-31" },
    { key: "2026-06", label: "June 2026", from: "2026-06-01", to: "2026-06-30" },
  ],
};

export const QUARTERLY: GstPeriods = {
  frequency: "quarterly",
  periods: [
    { key: "2026-27-Q1", label: "Apr–Jun 2026", from: "2026-04-01", to: "2026-06-30" },
    { key: "2026-27-Q2", label: "Jul–Sep 2026", from: "2026-07-01", to: "2026-09-30" },
    { key: "2026-27-Q3", label: "Oct–Dec 2026", from: "2026-10-01", to: "2026-12-31" },
    { key: "2027-Q4", label: "Jan–Mar 2027", from: "2027-01-01", to: "2027-03-31" },
  ],
};

/** B2B: 1,00,000 @18% intra → 9,000 + 9,000; B2CS: 50,000 @5% in 29 → 1,250 + 1,250. */
export const GSTR1: Gstr1 = {
  period: "2026-05",
  company_gstin: "29AAAAA0000A1ZY",
  sections: {
    b2b: [
      {
        gstin: "29BBBBB1111B1Z5",
        party_name: "Acme Traders",
        invoice_no: "INV-001",
        invoice_date: "2026-05-04",
        invoice_value: "118000.00",
        place_of_supply: "29",
        reverse_charge: "N",
        rate: "18",
        taxable: "100000.00",
        igst: "0.00",
        cgst: "9000.00",
        sgst: "9000.00",
        cess: "0.00",
      },
    ],
    b2cl: [],
    b2cs: [
      {
        type: "OE",
        place_of_supply: "29",
        rate: "5",
        taxable: "50000.00",
        igst: "0.00",
        cgst: "1250.00",
        sgst: "1250.00",
        cess: "0.00",
      },
      {
        type: "OE",
        place_of_supply: "29",
        rate: "18",
        taxable: "-10000.00",
        igst: "0.00",
        cgst: "-900.00",
        sgst: "-900.00",
        cess: "0.00",
      },
    ],
    cdnr: [],
    cdnur: [],
    exemp: [
      { description: "Inter-state supplies to registered persons", nil_rated: "0.00" },
    ],
    hsn_b2b: [
      {
        hsn: "9983",
        description: "",
        uqc: "NOS",
        rate: "18",
        total_qty: "1",
        total_value: "118000.00",
        taxable: "100000.00",
        igst: "0.00",
        cgst: "9000.00",
        sgst: "9000.00",
        cess: "0.00",
      },
    ],
    hsn_b2c: [],
    docs: [
      {
        nature: "Invoices for outward supply",
        from: "INV-001",
        to: "INV-012",
        total: 12,
        cancelled: 1,
      },
    ],
  },
  // only some sections carry a server total: the others fall back to the rows
  totals: {
    b2b: { taxable: "100000.00", igst: "0.00", cgst: "9000.00", sgst: "9000.00", cess: "0.00" },
  },
};

/** Output 18,000 (IGST 0, CGST 9,000, SGST 9,000) − ITC (CGST 4,000, SGST 4,000, IGST 2,000). */
export const GSTR3B: Gstr3b = {
  period: "2026-05",
  "3_1": {
    a: { taxable: "100000.00", igst: "0.00", cgst: "9000.00", sgst: "9000.00", cess: "0.00" },
    b: { taxable: "0.00", igst: "0.00", cgst: "0.00", sgst: "0.00", cess: "0.00" },
    c: { taxable: "5000.00" },
    d: { taxable: "0.00", igst: "0.00", cgst: "0.00", sgst: "0.00", cess: "0.00" },
    e: { taxable: "0.00" },
  },
  "4": {
    a5: { igst: "2000.00", cgst: "4000.00", sgst: "4000.00", cess: "0.00" },
    b2: { igst: "0.00", cgst: "0.00", sgst: "0.00", cess: "0.00" },
    d: { igst: "0.00", cgst: "0.00", sgst: "0.00", cess: "0.00" },
    net: { igst: "2000.00", cgst: "4000.00", sgst: "4000.00", cess: "0.00" },
  },
  "5": { inter: "1000.00", intra: "2500.00" },
  "6_1": {
    heads: [
      {
        head: "IGST",
        liability: "0.00",
        paid_by: { igst: "0.00", cgst: "0.00", sgst: "0.00" },
        cash: "0.00",
        carry_forward: "0.00",
      },
      {
        head: "CGST",
        liability: "9000.00",
        paid_by: { igst: "2000.00", cgst: "4000.00", sgst: "0.00" },
        cash: "3000.00",
        carry_forward: "0.00",
      },
      {
        head: "SGST",
        liability: "9000.00",
        paid_by: { igst: "0.00", cgst: "0.00", sgst: "4000.00" },
        cash: "5000.00",
        carry_forward: "0.00",
      },
    ],
  },
  itc_basis: "books",
};

/** Plan 0018 E-C7: one intra-state RCM freight purchase (10,000 @5%). */
export const GSTR3B_RCM: Gstr3b = {
  ...GSTR3B,
  "3_1": {
    ...GSTR3B["3_1"],
    d: { taxable: "10000.00", igst: "0.00", cgst: "250.00", sgst: "250.00", cess: "0.00" },
  },
  "4": {
    ...GSTR3B["4"],
    a3: { igst: "0.00", cgst: "250.00", sgst: "250.00", cess: "0.00" },
  },
  "6_1": {
    heads: GSTR3B["6_1"].heads.map((h) => ({
      ...h,
      rcm:
        h.head === "IGST"
          ? { liability: "0.00", cash: "0.00" }
          : { liability: "250.00", cash: "250.00" },
    })),
  },
};

export const OUTPUT_REGISTER: Register = {
  period: "2026-05",
  rows: [
    {
      voucher_id: "v-1",
      number: "SAL-0001",
      type: "Sales",
      date: "2026-05-04",
      party_name: "Acme Traders",
      gstin: "29BBBBB1111B1Z5",
      invoice_no: "INV-001",
      place_of_supply: "29",
      rate: "18",
      taxable: "100000.00",
      igst: "0.00",
      cgst: "9000.00",
      sgst: "9000.00",
      cess: "0.00",
      total: "118000.00",
    },
    {
      voucher_id: "v-2",
      number: "CRN-0001",
      type: "Credit Note",
      date: "2026-05-20",
      party_name: "Acme Traders",
      gstin: "29BBBBB1111B1Z5",
      invoice_no: "CRN-0001",
      place_of_supply: "29",
      rate: "18",
      taxable: "-10000.00",
      igst: "0.00",
      cgst: "-900.00",
      sgst: "-900.00",
      cess: "0.00",
      total: "-11800.00",
    },
  ],
  totals: {
    taxable: "90000.00",
    igst: "0.00",
    cgst: "8100.00",
    sgst: "8100.00",
    cess: "0.00",
    total: "106200.00",
  },
};

export const EXCEPTIONS: GstException[] = [
  {
    voucher_id: "v-9",
    number: "SAL-0009",
    type: "Sales",
    date: "2026-05-09",
    kind: "no_gst_lines",
    message: "No GST detail was saved on this voucher.",
    treatment: "excluded",
  },
  {
    voucher_id: "v-10",
    number: "PUR-0003",
    type: "Purchase",
    date: "2026-05-12",
    kind: "purchase_without_invoice_no",
    message: "No supplier invoice number.",
    treatment: "included",
  },
  {
    voucher_id: "v-11",
    number: "SAL-0004",
    type: "Sales",
    date: "2026-05-15",
    kind: "incomplete_gst_detail",
    message: "GST detail is incomplete.",
    treatment: "included",
  },
];
