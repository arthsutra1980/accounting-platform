/**
 * GST purchase reconciliation API (plan 0018 Phase D, contract D-C1…D-C8,
 * FROZEN v1). Routes under `/api/v1/gst/recon`; viewing `reports:read`,
 * uploading and actions `vouchers:write`. Money is decimal strings.
 */
import { apiFetch, API_BASE } from "./client";
import type { TaxHeads } from "./gst";

export type ReconSourceKind = "gstr2a" | "gstr2b";
/** D-C5 */
export const RECON_OUTCOMES = [
  "matched",
  "amount_mismatch",
  "missing_in_portal",
  "missing_in_books",
  "suggested",
] as const;
export type ReconOutcome = (typeof RECON_OUTCOMES)[number];
export const RECON_FLAGS = [
  "period_mismatch",
  "duplicate_in_portal",
  "duplicate_in_books",
  "rcm_mismatch",
  "itc_not_available",
  "rate_derived",
] as const;
export type ReconFlag = (typeof RECON_FLAGS)[number];
export type ReconMatchKind = "exact" | "normalised" | "suggested";
/** D-C6 actions */
export const RECON_ACTIONS = ["accept", "reject", "resolve", "ignore", "link"] as const;
export type ReconAction = (typeof RECON_ACTIONS)[number];

/** Per-head amounts (the ITC summary has no `taxable`). */
export type ReconHeads = Partial<TaxHeads>;
export interface GstReconLine extends ReconHeads {
  rate?: string | number | null;
}

/** Counts per outcome (+ `unreadable`); keys the server leaves out read as 0. */
export type ReconCounts = Partial<Record<ReconOutcome | "unreadable" | "total", number>>;

export interface ReconRun {
  id: string;
  period: string;
  source_kind: ReconSourceKind;
  file_name: string;
  created_at: string;
  created_by_name?: string | null;
  counts?: ReconCounts;
  status?: "ready" | "failed";
  config?: { tolerance?: string | number; date_window_days?: number } | null;
}

/** D-C7 */
export interface GstReconSummary {
  itc_books: ReconHeads;
  itc_portal: ReconHeads;
  eligible: ReconHeads;
  at_risk: ReconHeads;
  mismatch: ReconHeads;
  not_in_books: ReconHeads;
}

export interface ReconPortalDoc {
  doc_type?: string;
  supplier_gstin?: string | null;
  supplier_name?: string | null;
  doc_no?: string | null;
  doc_date?: string | null;
  doc_value?: string | null;
  lines?: GstReconLine[];
}
export interface ReconBookDoc {
  voucher_id: string;
  number?: string | null;
  date?: string | null;
  party_name?: string | null;
  gstin?: string | null;
  invoice_no?: string | null;
  lines?: GstReconLine[];
  /** E-C7 */
  reverse_charge?: boolean;
}
export interface ReconResult {
  id: string;
  outcome: ReconOutcome;
  match_kind: ReconMatchKind | null;
  /** latest action name, or "open" */
  state: string;
  portal: ReconPortalDoc | null;
  book: ReconBookDoc | null;
  diffs: ReconHeads | null;
  flags: string[];
}
export interface ReconDetail {
  run: ReconRun;
  summary: GstReconSummary;
  results: { items: ReconResult[]; total: number };
}

export interface ReconDetailQuery {
  outcome?: string | null;
  flag?: string | null;
  q?: string | null;
  page?: number;
  pageSize?: number;
}

export interface ReconUploadInput {
  file: File;
  period: string;
  sourceKind?: ReconSourceKind;
  tolerance?: string | null;
  dateWindowDays?: string | null;
}
export interface ReconActionInput {
  action: ReconAction;
  note?: string;
  voucher_id?: string;
}

/** 404 / 409 / 422 are normal answers the screens explain. */
const REFUSALS = [404, 409, 422];
const ROOT = "/api/v1/gst/recon/runs";
const id_ = encodeURIComponent;

const qs = (values: Record<string, string | null | undefined>) => {
  const p = new URLSearchParams();
  for (const [k, v] of Object.entries(values)) if (v) p.set(k, v);
  const s = p.toString();
  return s ? `?${s}` : "";
};

/** The detail route's query string (pure; tested). */
export const reconDetailQuery = (q: ReconDetailQuery = {}) =>
  qs({
    outcome: q.outcome,
    flag: q.flag,
    q: q.q?.trim(),
    page: q.page && q.page > 1 ? String(q.page) : null,
    page_size: q.pageSize ? String(q.pageSize) : null,
  });

/** The multipart body of a run upload (pure; tested). Empty options are left out. */
export function reconUploadForm(i: ReconUploadInput): FormData {
  const fd = new FormData();
  fd.append("file", i.file);
  fd.append("period", i.period);
  fd.append("source_kind", i.sourceKind ?? "gstr2a");
  if (i.tolerance?.trim()) fd.append("tolerance", i.tolerance.trim());
  if (i.dateWindowDays?.trim()) fd.append("date_window_days", i.dateWindowDays.trim());
  return fd;
}

/** D-C6 — 201 `{run}`; the browser sets the multipart boundary itself. */
export const createReconRun = (i: ReconUploadInput) =>
  apiFetch<{ run: ReconRun }>(
    ROOT,
    { method: "POST", body: reconUploadForm(i) },
    REFUSALS
  ).then((r) => r.run);

export const listReconRuns = (period: string) =>
  apiFetch<ReconRun[]>(`${ROOT}${qs({ period })}`, undefined, REFUSALS);

export const getReconRun = (runId: string, q: ReconDetailQuery = {}) =>
  apiFetch<ReconDetail>(`${ROOT}/${id_(runId)}${reconDetailQuery(q)}`, undefined, REFUSALS);

export const postReconAction = (
  runId: string,
  resultId: string,
  input: ReconActionInput
) =>
  apiFetch<unknown>(
    `${ROOT}/${id_(runId)}/results/${id_(resultId)}/actions`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(input),
    },
    REFUSALS
  );

/** Plain GET link: the browser sends the session cookie and saves the file. */
export const reconRunXlsxUrl = (runId: string) =>
  `${API_BASE}${ROOT}/${id_(runId)}.xlsx`;
