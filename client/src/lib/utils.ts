import { clsx, type ClassValue } from "clsx";
import { twMerge } from "tailwind-merge";

/** Merge class names, resolving Tailwind conflicts (last wins). */
export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs));
}

const MONTHS = ["Jan","Feb","Mar","Apr","May","Jun","Jul","Aug","Sep","Oct","Nov","Dec"];

/** ISO YYYY-MM-DD → Tally-style D-MMM-YYYY (or "" if not a valid date). */
export function formatDisplayDate(iso: string): string {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(iso);
  if (!m) return "";
  return `${Number(m[3])}-${MONTHS[Number(m[2]) - 1]}-${m[1]}`;
}

/** A Date as ISO YYYY-MM-DD in the browser's time zone. */
function localIso(d: Date): string {
  const p = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`;
}

/** Today as ISO YYYY-MM-DD (local). */
export function todayIso(): string {
  return localIso(new Date());
}

/** A server timestamp (UTC, e.g. created_at) → D-MMM-YYYY on the local calendar
 *  ("" if unparseable). Slicing the UTC string would show the previous day for
 *  anything stamped between midnight and 05:30 IST. */
export function formatDisplayTimestampDate(ts: string | null | undefined): string {
  const d = ts ? new Date(ts) : null;
  return d && !Number.isNaN(d.getTime()) ? formatDisplayDate(localIso(d)) : "";
}

/** Format a number as Indian-rupee currency (₹1,22,562.00). */
export function formatInr(n: number | null | undefined): string {
  if (n === null || n === undefined || Number.isNaN(n)) return "—";
  return new Intl.NumberFormat("en-IN", {
    style: "currency",
    currency: "INR",
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  }).format(n);
}
