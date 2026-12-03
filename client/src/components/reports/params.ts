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

/** The query string for a set of params (no "?"; unset ones left out). */
export function reportSearch(params: object): string {
  const q = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) if (v) q.set(k, String(v));
  return q.toString();
}
