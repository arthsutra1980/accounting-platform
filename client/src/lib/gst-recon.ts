/**
 * Pure helpers for the Reconciliation screens (plan 0018 D5): URL params,
 * labels, upload validation, which actions an outcome offers. Money stays
 * decimal strings; sums go through paise.
 */
import type {
  ReconAction,
  ReconCounts,
  ReconHeads,
  ReconOutcome,
  ReconResult,
} from "@/lib/api";
import { ApiError } from "@/lib/api/errors";
import { money, paiseToDecimal, sumPaise } from "@/lib/money";

export const PAGE_SIZE = 50;

export const OUTCOME_LABEL: Record<ReconOutcome, string> = {
  matched: "Matched",
  amount_mismatch: "Amount mismatch",
  missing_in_portal: "In books, not in portal",
  missing_in_books: "In portal, not in books",
  suggested: "Suggested",
};
/** Tab order: what needs a decision first. */
export const OUTCOME_TABS: ReconOutcome[] = [
  "suggested",
  "amount_mismatch",
  "missing_in_portal",
  "missing_in_books",
  "matched",
];
export const OUTCOME_TONE: Record<ReconOutcome, "good" | "warn" | "bad" | "info"> = {
  matched: "good",
  amount_mismatch: "warn",
  missing_in_portal: "bad",
  missing_in_books: "warn",
  suggested: "info",
};
export const FLAG_LABEL: Record<string, string> = {
  period_mismatch: "Period mismatch",
  duplicate_in_portal: "Duplicate in portal",
  duplicate_in_books: "Duplicate in books",
  rcm_mismatch: "RCM mismatch",
  itc_not_available: "ITC not available",
  rate_derived: "Rate derived",
};
export const flagLabel = (f: string) => FLAG_LABEL[f] ?? f.replace(/_/g, " ");

export const STATE_LABEL: Record<string, string> = {
  open: "Open",
  accept: "Accepted",
  reject: "Rejected",
  resolve: "Resolved",
  ignore: "Ignored",
  link: "Linked",
};
export const stateLabel = (s: string) => STATE_LABEL[s] ?? s;
export const MATCH_KIND_LABEL: Record<string, string> = {
  exact: "Exact",
  normalised: "Normalised no.",
  suggested: "Suggested",
};

export const ACTION_LABEL: Record<ReconAction, string> = {
  accept: "Accept",
  reject: "Reject",
  resolve: "Mark resolved",
  ignore: "Ignore",
  link: "Link…",
};
/** D-C6: resolve and ignore need a note. */
export const NOTE_REQUIRED: ReconAction[] = ["resolve", "ignore"];

/**
 * Actions the contract allows on an outcome (D-C6): accept/reject only on
 * suggested; link only on the two "missing" outcomes; resolve/ignore on any
 * non-matched one. The one the result already stands on is left out, so a
 * decision can still be changed (actions are append-only).
 */
export function availableActions(r: Pick<ReconResult, "outcome" | "state">): ReconAction[] {
  const o = r.outcome;
  if (o === "matched") return [];
  const out: ReconAction[] = [];
  if (o === "suggested") out.push("accept", "reject");
  if (o === "missing_in_portal" || o === "missing_in_books") out.push("link");
  out.push("resolve", "ignore");
  return out.filter((a) => a !== r.state);
}

// ——— URL state ——————————————————————————————————————————————
export interface ReconParams {
  fy: string;
  period: string;
  run: string;
  outcome: ReconOutcome | "";
  flag: string;
  q: string;
  page: number;
}
type Query = { get(key: string): string | null };
const PERIOD_KEY = /^\d{4}-\d{2}(-Q[1-4])?$/;

export const readReconParams = (p: Query): ReconParams => {
  const outcome = (p.get("outcome") ?? "") as ReconOutcome;
  const period = p.get("period") ?? "";
  const page = Number(p.get("page"));
  return {
    fy: p.get("fy") ?? "",
    period: PERIOD_KEY.test(period) ? period : "",
    run: p.get("run") ?? "",
    outcome: OUTCOME_TABS.includes(outcome) ? outcome : "",
    flag: p.get("flag") ?? "",
    q: p.get("q") ?? "",
    page: Number.isInteger(page) && page > 1 ? page : 1,
  };
};

/** Count shown on an outcome tab; undefined when the server sent none. */
export const outcomeCount = (counts: ReconCounts | undefined, o: ReconOutcome) =>
  counts?.[o];

// ——— upload form ————————————————————————————————————————————
export interface UploadDraft {
  file: File | null;
  period: string;
  tolerance: string;
  dateWindowDays: string;
}
export type UploadErrors = Partial<Record<"file" | "period" | "tolerance" | "dateWindowDays", string>>;

/** D-C6: `.xlsx`, a period, tolerance 0–100 (₹), date window whole days 0–31. */
export function validateUpload(d: UploadDraft): UploadErrors {
  const e: UploadErrors = {};
  if (!d.period) e.period = "Choose the period this file is for.";
  if (!d.file) e.file = "Choose the portal Excel (.xlsx) file.";
  else if (!/\.xlsx$/i.test(d.file.name)) e.file = "The file must be an Excel .xlsx workbook.";
  const tol = d.tolerance.trim();
  if (tol && !(/^\d+(\.\d{1,2})?$/.test(tol) && Number(tol) <= 100))
    e.tolerance = "Tolerance is an amount in ₹ from 0 to 100.";
  const win = d.dateWindowDays.trim();
  if (win && !(/^\d+$/.test(win) && Number(win) <= 31))
    e.dateWindowDays = "Date window is whole days from 0 to 31.";
  return e;
}

// ——— messages ———————————————————————————————————————————————
/**
 * A refusal the screens show as written: 404/409 carry the server's curated
 * text (ApiError.message), and so does a 422 on upload/actions here, since the
 * contract gives it a reason ("no readable document", "note required").
 */
export function reconRefusal(err: unknown): string | null {
  if (!(err instanceof ApiError) || ![404, 409, 422].includes(err.status)) return null;
  return typeof err.detail === "string" ? err.detail : err.message;
}
export const isNoReconRun = (err: unknown) =>
  err instanceof ApiError && err.status === 409;

// ——— amounts ————————————————————————————————————————————————
export const HEAD_KEYS = ["igst", "cgst", "sgst", "cess"] as const;
export const HEAD_LABEL = { igst: "IGST", cgst: "CGST", sgst: "SGST", cess: "Cess" } as const;

/** Sum of the heads (exact, via paise); null when nothing numeric. */
export function headsTotal(h: ReconHeads | null | undefined): string | null {
  if (!h) return null;
  const vals = HEAD_KEYS.map((k) => h[k]).filter((v): v is string => typeof v === "string");
  const s = sumPaise(vals);
  return s === null ? null : paiseToDecimal(s);
}

/** Per-head sum over a document's lines (a portal/book doc has one line per rate). */
export function linesTotals(
  lines: { taxable?: string; igst?: string; cgst?: string; sgst?: string; cess?: string }[] | undefined
): Record<"taxable" | (typeof HEAD_KEYS)[number], string> | null {
  if (!lines || lines.length === 0) return null;
  const out = {} as Record<"taxable" | (typeof HEAD_KEYS)[number], string>;
  for (const k of ["taxable", ...HEAD_KEYS] as const) {
    const s = sumPaise(lines.map((l) => l[k] ?? "0.00"));
    out[k] = s === null ? "0.00" : paiseToDecimal(s);
  }
  return out;
}

/** A diff worth a highlight: non-zero. */
export const isNonZero = (v: string | undefined | null) =>
  !!v && !money(v).isZero && money(v).paise !== null;
