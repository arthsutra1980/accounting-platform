/**
 * Report filters live in the URL (plan 0014): `?fy=&from=&to=` (Day Book, P&L)
 * or `?fy=&as_of=` (Balance Sheet). "" = unset, so the server's default applies.
 * Pure — no React.
 */
type Query = { get(key: string): string | null };

export interface RangeParams {
  fy: string;
  from: string;
  to: string;
}

export interface AsOfParams {
  fy: string;
  as_of: string;
}

const ISO = /^\d{4}-\d{2}-\d{2}$/;
/** A badly shaped date is dropped; an impossible one is the server's to refuse. */
const date = (p: Query, key: string) => {
  const v = p.get(key) ?? "";
  return ISO.test(v) ? v : "";
};

export const readRangeParams = (p: Query): RangeParams => ({
  fy: p.get("fy") ?? "",
  from: date(p, "from"),
  to: date(p, "to"),
});

export const readAsOfParams = (p: Query): AsOfParams => ({
  fy: p.get("fy") ?? "",
  as_of: date(p, "as_of"),
});

/** Day Book: the range plus its own filters. */
export interface DayBookParams extends RangeParams {
  q: string;
  /** "false" = hide cancelled pairs */
  include_cancelled: "" | "false";
  /** "" = page 1 */
  page: string;
}

/** The server's `q` limit (D10). */
export const SEARCH_MAX = 100;

export const readDayBookParams = (p: Query): DayBookParams => {
  const page = p.get("page") ?? "";
  return {
    ...readRangeParams(p),
    q: (p.get("q") ?? "").trim().slice(0, SEARCH_MAX),
    include_cancelled: p.get("include_cancelled") === "false" ? "false" : "",
    page: /^[1-9]\d{0,6}$/.test(page) && page !== "1" ? page : "",
  };
};

/** The query string for a set of params (no "?"; unset ones left out). */
export function reportSearch(params: object): string {
  const q = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) if (v) q.set(k, String(v));
  return q.toString();
}
