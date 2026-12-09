/** Plan 0018 Phase D (frozen contract v1) — hand-computed example runs. */
import type { GstReconSummary, ReconDetail, ReconResult, ReconRun } from "@/lib/api";

const L = (rate: string, taxable: string, igst: string, cgst: string, sgst: string) => ({
  rate,
  taxable,
  igst,
  cgst,
  sgst,
  cess: "0.00",
});

export const RUN: ReconRun = {
  id: "run-2",
  period: "2026-05",
  source_kind: "gstr2a",
  file_name: "GSTR-2A-May.xlsx",
  created_at: "2026-06-02T10:00:00Z",
  created_by_name: "Asha Rao",
  status: "ready",
  config: { tolerance: "1.00", date_window_days: 7 },
  counts: {
    matched: 2,
    amount_mismatch: 1,
    missing_in_portal: 1,
    missing_in_books: 1,
    suggested: 1,
    unreadable: 0,
  },
};
export const OLDER_RUN: ReconRun = {
  ...RUN,
  id: "run-1",
  file_name: "GSTR-2A-May-v1.xlsx",
  created_at: "2026-06-01T10:00:00Z",
  counts: { matched: 1 },
};

const portal = (no: string, gstin: string, name: string, lines = [L("18", "1000.00", "0.00", "90.00", "90.00")]) => ({
  doc_type: "invoice",
  supplier_gstin: gstin,
  supplier_name: name,
  doc_no: no,
  doc_date: "2026-05-04",
  doc_value: "1180.00",
  lines,
});
const book = (id: string, number: string, invNo: string, gstin: string, name: string, lines = [L("18", "1000.00", "0.00", "90.00", "90.00")]) => ({
  voucher_id: id,
  number,
  date: "2026-05-05",
  party_name: name,
  gstin,
  invoice_no: invNo,
  lines,
});
const Z = { taxable: "0.00", igst: "0.00", cgst: "0.00", sgst: "0.00", cess: "0.00" };

const G_MI = "29AAAAA1111A1Z1";
const G_BOLT = "29BBBBB2222B1Z2";
const G_ACME = "27CCCCC3333C1Z3";

export const MATCHED: ReconResult = {
  id: "res-matched",
  outcome: "matched",
  match_kind: "normalised",
  state: "open",
  portal: portal("MI-SALES/124", G_MI, "MI Sales"),
  book: book("v-1", "PUR-0001", "MISALES124", G_MI, "MI Sales"),
  diffs: Z,
  flags: [],
};
export const MISMATCH: ReconResult = {
  id: "res-mismatch",
  outcome: "amount_mismatch",
  match_kind: "exact",
  state: "open",
  portal: portal("B-77", G_BOLT, "Bolt Supplies", [L("18", "1000.00", "0.00", "90.00", "90.00")]),
  book: book("v-2", "PUR-0002", "B-77", G_BOLT, "Bolt Supplies", [L("18", "1000.00", "0.00", "92.50", "92.50")]),
  diffs: { ...Z, cgst: "-2.50", sgst: "-2.50" },
  flags: ["period_mismatch"],
};
export const SUGGESTED: ReconResult = {
  id: "res-suggested",
  outcome: "suggested",
  match_kind: "suggested",
  state: "open",
  portal: portal("AC-9", G_ACME, "Acme Traders"),
  book: book("v-3", "PUR-0003", "AC/09", G_ACME, "Acme Traders"),
  diffs: Z,
  flags: [],
};
export const NOT_IN_PORTAL: ReconResult = {
  id: "res-risk",
  outcome: "missing_in_portal",
  match_kind: null,
  state: "open",
  portal: null,
  book: book("v-4", "PUR-0004", "ZX-1", G_MI, "MI Sales"),
  diffs: null,
  flags: ["duplicate_in_books"],
};
export const NOT_IN_BOOKS: ReconResult = {
  id: "res-notbooks",
  outcome: "missing_in_books",
  match_kind: null,
  state: "open",
  portal: portal("ZX-1-PORTAL", G_MI, "MI Sales"),
  book: null,
  diffs: null,
  flags: ["rate_derived"],
};

const H = (igst: string, cgst: string, sgst: string, cess = "0.00") => ({ igst, cgst, sgst, cess });
export const SUMMARY: GstReconSummary = {
  itc_books: H("0.00", "500.00", "500.00"),
  itc_portal: H("100.00", "450.00", "450.00"),
  eligible: H("0.00", "300.00", "300.00"),
  at_risk: H("0.00", "90.00", "90.00"),
  mismatch: H("0.00", "2.50", "2.50"),
  not_in_books: H("100.00", "0.00", "0.00"),
};

export const DETAIL: ReconDetail = {
  run: RUN,
  summary: SUMMARY,
  results: {
    items: [SUGGESTED, MISMATCH, NOT_IN_PORTAL, NOT_IN_BOOKS, MATCHED],
    total: 5,
  },
};
