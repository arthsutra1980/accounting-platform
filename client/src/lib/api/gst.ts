/**
 * GST page API (plan 0018 Phase C, contract C-C1…C-C8, FROZEN v1). All routes
 * are `/api/v1/gst/*`, permission `reports:read`. Money is decimal strings.
 */
import { apiFetch, API_BASE } from "./client";

export type GstFrequency = "monthly" | "quarterly";

/** C-C2 */
export interface GstPeriod {
  /** "2026-05" or "2026-27-Q1" */
  key: string;
  label: string;
  from: string;
  to: string;
}
export interface GstPeriods {
  frequency: GstFrequency;
  periods: GstPeriod[];
}

export interface TaxHeads {
  taxable: string;
  igst: string;
  cgst: string;
  sgst: string;
  cess: string;
}

/** C-C4: rows are keyed by the column names of the contract. */
export type Gstr1Row = Record<string, string | number | null | undefined>;
export const GSTR1_SECTIONS = [
  "b2b",
  "b2cl",
  "b2cs",
  "cdnr",
  "cdnur",
  "exemp",
  "hsn_b2b",
  "hsn_b2c",
  "docs",
] as const;
export type Gstr1Section = (typeof GSTR1_SECTIONS)[number];
export interface Gstr1 {
  period: string;
  company_gstin: string;
  sections: Record<Gstr1Section, Gstr1Row[]>;
  /** per section (and overall) taxable + each head */
  totals?: Record<string, Partial<TaxHeads> | undefined>;
}

/** C-C5 */
export type Money3b = Partial<TaxHeads>;
export interface Gstr3b {
  period: string;
  "3_1": { a: Money3b; b: Money3b; c: Money3b; d: Money3b; e: Money3b };
  /** E-C7: `a3` ITC on reverse charge (books); `net = a3 + a5 − b2` */
  "4": { a3?: Money3b; a5: Money3b; b2: Money3b; d: Money3b; net: Money3b };
  "5": { inter: string; intra: string };
  "6_1": {
    heads: {
      head: string;
      liability: string;
      paid_by: { igst: string; cgst: string; sgst: string; cess?: string };
      cash: string;
      carry_forward: string;
      /** E-C7: the head's reverse-charge tax, always paid in cash */
      rcm?: { liability: string; cash: string };
    }[];
  };
  itc_basis: "books" | "reconciliation";
  /** the run behind a reconciliation basis (plan 0018 D-C7) */
  itc_run_id?: string | null;
}

/** C-C6 */
export type RegisterDirection = "output" | "input";
export interface RegisterRow {
  voucher_id: string;
  number: string;
  type: string;
  date: string;
  party_name: string;
  gstin: string | null;
  invoice_no: string | null;
  place_of_supply: string | null;
  rate: string;
  taxable: string;
  igst: string;
  cgst: string;
  sgst: string;
  cess: string;
  /** E-C7: input — taxable + taxes for an RCM row */
  total: string;
  /** E-C7 */
  reverse_charge?: boolean;
}
export interface Register {
  period: string;
  rows: RegisterRow[];
  totals: Partial<TaxHeads> & { total?: string };
}
export interface RegisterQuery {
  period: string;
  partyLedgerId?: string | null;
  gstRate?: string | null;
}

/** C-C7 */
export type GstExceptionKind =
  | "no_gst_lines"
  | "incomplete_gst_detail"
  | "purchase_without_invoice_no"
  | "registered_party_without_gstin"
  | "reversed_later"
  | "missing_hsn"
  /** E-C7: purchase/debit note from a usually-RCM supplier booked forward charge */
  | "rcm_supplier_forward_charge";
export interface GstException {
  voucher_id: string;
  number: string;
  type: string;
  date: string;
  kind: GstExceptionKind;
  message: string;
  treatment: "included" | "excluded";
}

const REFUSALS = [404, 409, 422];
const qs = (values: Record<string, string | null | undefined>) => {
  const p = new URLSearchParams();
  for (const [k, v] of Object.entries(values)) if (v) p.set(k, v);
  const s = p.toString();
  return s ? `?${s}` : "";
};
const ROOT = "/api/v1/gst";

export const getGstPeriods = (fyId?: string | null) =>
  apiFetch<GstPeriods>(`${ROOT}/periods${qs({ fy_id: fyId })}`, undefined, REFUSALS);

export const getGstr1 = (period: string) =>
  apiFetch<Gstr1>(`${ROOT}/gstr1${qs({ period })}`, undefined, REFUSALS);

/** `itcBasis` "reconciliation" (plan 0018 D-C7): 409 when the period has no run. */
export const getGstr3b = (period: string, itcBasis?: "reconciliation") =>
  apiFetch<Gstr3b>(
    `${ROOT}/gstr3b${qs({ period, itc_basis: itcBasis })}`,
    undefined,
    REFUSALS
  );

const registerQs = (q: RegisterQuery) =>
  qs({ period: q.period, party_ledger_id: q.partyLedgerId, gst_rate: q.gstRate });

export const getGstRegister = (dir: RegisterDirection, q: RegisterQuery) =>
  apiFetch<Register>(
    `${ROOT}/registers/${dir}${registerQs(q)}`,
    undefined,
    REFUSALS
  );

export const getGstExceptions = (period: string) =>
  apiFetch<GstException[]>(`${ROOT}/exceptions${qs({ period })}`, undefined, REFUSALS);

/** C-C8 — plain GET links: the browser sends the session cookie and saves the file. */
export const gstr1XlsxUrl = (period: string) =>
  `${API_BASE}${ROOT}/gstr1.xlsx${qs({ period })}`;
export const gstr3bXlsxUrl = (period: string) =>
  `${API_BASE}${ROOT}/gstr3b.xlsx${qs({ period })}`;
export const registerXlsxUrl = (dir: RegisterDirection, q: RegisterQuery) =>
  `${API_BASE}${ROOT}/registers/${dir}.xlsx${registerQs(q)}`;
