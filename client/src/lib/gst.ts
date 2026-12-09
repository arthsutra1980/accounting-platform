/**
 * Pure helpers for the GST page (plan 0018 C4): URL params, period choice,
 * table layouts. Money stays decimal strings; sums go through paise.
 */
import type {
  Gstr1,
  Gstr1Row,
  Gstr1Section,
  GstPeriod,
  RegisterDirection,
  TaxHeads,
} from "@/lib/api";
import { money, paiseToDecimal, sumPaise } from "@/lib/money";

export const GST_TABS = ["gstr1", "gstr3b", "output", "input"] as const;
export type GstTab = (typeof GST_TABS)[number];
export const GST_TAB_LABEL: Record<GstTab, string> = {
  gstr1: "GSTR-1",
  gstr3b: "GSTR-3B",
  output: "Output register",
  input: "Input register",
};
export const registerDirection = (t: GstTab): RegisterDirection | null =>
  t === "output" || t === "input" ? t : null;

/** `?fy=&tab=&period=&party=&rate=`; "" = unset. */
export interface GstParams {
  fy: string;
  tab: GstTab;
  period: string;
  party: string;
  rate: string;
}
type Query = { get(key: string): string | null };
const PERIOD_KEY = /^\d{4}-\d{2}(-Q[1-4])?$/;

export const readGstParams = (p: Query): GstParams => {
  const tab = p.get("tab") as GstTab;
  const period = p.get("period") ?? "";
  const rate = p.get("rate") ?? "";
  return {
    fy: p.get("fy") ?? "",
    tab: GST_TABS.includes(tab) ? tab : "gstr1",
    period: PERIOD_KEY.test(period) ? period : "",
    party: p.get("party") ?? "",
    rate: /^\d{1,2}(\.\d{1,2})?$/.test(rate) ? rate : "",
  };
};

/** GST rates offered by the register filter (a slab not listed still shows in rows). */
export const RATE_OPTIONS = ["0", "3", "5", "12", "18", "28", "40"];

/**
 * The period a picker starts on: the one containing `today`, else the last one
 * (a finished year opens on its final period). `chosen` wins when set.
 */
export function pickPeriod(
  periods: GstPeriod[],
  chosen: string,
  today: string
): string {
  if (chosen) return chosen;
  if (periods.length === 0) return "";
  const now = periods.find((p) => p.from <= today && today <= p.to);
  return (now ?? periods[periods.length - 1]).key;
}

export const isQuarterKey = (key: string) => /-Q[1-4]$/.test(key);

// ——— GSTR-1 tables ————————————————————————————————————————————
export type ColKind = "text" | "money" | "num" | "date";
export interface Col {
  key: string;
  label: string;
  kind?: ColKind;
}
const T = (key: string, label: string): Col => ({ key, label });
const M = (key: string, label: string): Col => ({ key, label, kind: "money" });
const D = (key: string, label: string): Col => ({ key, label, kind: "date" });
const N = (key: string, label: string): Col => ({ key, label, kind: "num" });
const TAX = [
  M("taxable", "Taxable"),
  M("igst", "IGST"),
  M("cgst", "CGST"),
  M("sgst", "SGST"),
  M("cess", "Cess"),
];
const INV = [
  T("invoice_no", "Invoice no."),
  D("invoice_date", "Date"),
  M("invoice_value", "Invoice value"),
  T("place_of_supply", "Place of supply"),
];

export const GSTR1_TITLES: Record<Gstr1Section, string> = {
  b2b: "B2B — registered customers",
  b2cl: "B2CL — large inter-state unregistered",
  b2cs: "B2CS — other unregistered",
  cdnr: "CDNR — credit/debit notes, registered",
  cdnur: "CDNUR — credit/debit notes, unregistered",
  exemp: "Nil-rated, exempt and non-GST supplies",
  hsn_b2b: "HSN summary — B2B",
  hsn_b2c: "HSN summary — B2C",
  docs: "Documents issued",
};

export const GSTR1_COLUMNS: Record<Gstr1Section, Col[] | null> = {
  b2b: [
    T("gstin", "GSTIN"),
    T("party_name", "Customer"),
    ...INV,
    T("reverse_charge", "RCM"),
    N("rate", "Rate %"),
    ...TAX,
  ],
  b2cl: [...INV, N("rate", "Rate %"), ...TAX],
  b2cs: [
    T("type", "Type"),
    T("place_of_supply", "Place of supply"),
    N("rate", "Rate %"),
    ...TAX,
  ],
  cdnr: [
    T("gstin", "GSTIN"),
    T("note_no", "Note no."),
    D("note_date", "Note date"),
    T("note_type", "Type"),
    T("original_invoice_no", "Original invoice"),
    D("original_invoice_date", "Original date"),
    T("place_of_supply", "Place of supply"),
    N("rate", "Rate %"),
    ...TAX,
  ],
  cdnur: [
    T("ur_type", "UR type"),
    T("note_no", "Note no."),
    D("note_date", "Note date"),
    T("note_type", "Type"),
    T("original_invoice_no", "Original invoice"),
    D("original_invoice_date", "Original date"),
    T("place_of_supply", "Place of supply"),
    N("rate", "Rate %"),
    ...TAX,
  ],
  // the contract doesn't pin the exemp row shape: columns follow the row keys
  exemp: null,
  hsn_b2b: [],
  hsn_b2c: [],
  docs: [
    T("nature", "Nature of document"),
    T("from", "From"),
    T("to", "To"),
    N("total", "Total"),
    N("cancelled", "Cancelled"),
  ],
};
const HSN: Col[] = [
  T("hsn", "HSN"),
  T("description", "Description"),
  T("uqc", "UQC"),
  N("rate", "Rate %"),
  N("total_qty", "Qty"),
  M("total_value", "Total value"),
  ...TAX,
];
GSTR1_COLUMNS.hsn_b2b = HSN;
GSTR1_COLUMNS.hsn_b2c = HSN;

const humanize = (k: string) => {
  const s = k.replace(/_/g, " ");
  return s.charAt(0).toUpperCase() + s.slice(1);
};
const MONEYISH = /^-?\d+\.\d{2}$/;

/** Columns for a section; `exemp` is laid out from its rows. */
export function gstr1Columns(section: Gstr1Section, rows: Gstr1Row[]): Col[] {
  const fixed = GSTR1_COLUMNS[section];
  if (fixed) return fixed;
  const keys = [...new Set(rows.flatMap((r) => Object.keys(r)))];
  return keys.map((k) =>
    rows.some((r) => typeof r[k] === "string" && MONEYISH.test(r[k] as string))
      ? M(k, humanize(k))
      : T(k, humanize(k))
  );
}

const HEADS = ["taxable", "igst", "cgst", "sgst", "cess"] as const;

/**
 * A section's footer: the server's `totals[section]` when it sent one,
 * otherwise the exact sum of the rows' tax columns. null = nothing to total
 * (docs, or no rows).
 */
export function sectionTotals(
  data: Gstr1,
  section: Gstr1Section,
  rows: Gstr1Row[]
): Partial<TaxHeads> | null {
  if (section === "docs" || rows.length === 0) return null;
  const sent = data.totals?.[section];
  if (sent && Object.keys(sent).length > 0) return sent;
  const out: Partial<TaxHeads> = {};
  for (const h of HEADS) {
    if (!rows.some((r) => typeof r[h] === "string")) continue;
    const sum = sumPaise(rows.map((r) => String(r[h] ?? "0.00")));
    if (sum !== null) out[h] = paiseToDecimal(sum);
  }
  return Object.keys(out).length ? out : null;
}

export const fmtMoney = (v: string | number | null | undefined) =>
  v === null || v === undefined || v === "" ? "—" : money(String(v)).formatted;

/** Display a cell by its kind (dates are ISO → dd/mm/yyyy by the caller's formatter). */
export function cellText(
  v: string | number | null | undefined,
  kind: ColKind | undefined,
  date: (iso: string) => string
): string {
  if (v === null || v === undefined || v === "") return "";
  if (kind === "money") return fmtMoney(v);
  if (kind === "date") return date(String(v));
  return String(v);
}
