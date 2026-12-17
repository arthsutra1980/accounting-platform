"use client";

/** Shared pieces of the platform admin screens (plan 0023). */
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";

export const card =
  "overflow-x-auto rounded-[var(--radius)] border border-border bg-surface shadow-[var(--shadow-card)]";
export const headRow =
  "border-b border-border text-left text-[12px] uppercase tracking-wide text-muted-2";
export const th = "px-4 py-3 font-semibold";
export const td = "px-4 py-3 align-top";
export const bodyRow = "border-b border-line-soft last:border-0";

export function PageTitle({
  title,
  children,
}: {
  title: string;
  /** actions on the right */
  children?: React.ReactNode;
}) {
  return (
    <div className="flex flex-wrap items-center justify-between gap-3">
      <h1 className="font-display text-[25px] font-semibold leading-tight">{title}</h1>
      {children}
    </div>
  );
}

const STATUS_TONE: Record<string, string> = {
  active: "bg-success-bg text-success-fg",
  invited: "bg-warning-bg text-warning-fg",
  suspended: "bg-danger-bg text-danger-fg",
  disabled: "bg-danger-bg text-danger-fg",
};

export function Status({ status }: { status: string }) {
  return (
    <span
      className={cn(
        "inline-flex rounded-full px-2.5 py-0.5 text-[11px] font-semibold capitalize",
        STATUS_TONE[status] ?? "bg-surface-muted text-muted"
      )}
    >
      {status}
    </span>
  );
}

export const shortDate = (iso: string) =>
  new Date(iso).toLocaleDateString("en-GB", {
    day: "numeric",
    month: "short",
    year: "numeric",
  });

export const count = (n: number, noun: string) => `${n} ${noun}${n === 1 ? "" : "s"}`;

export const control =
  "rounded-lg border border-border bg-surface px-3 py-1.5 text-[13.5px] text-fg focus:border-brand focus:outline-none focus:ring-2 focus:ring-brand-tint";

/** Search (on Enter) and a status filter; either change goes back to page 1. */
export function ListFilters({
  searchLabel,
  statuses,
  status,
  onSearch,
  onStatus,
}: {
  searchLabel: string;
  statuses: string[];
  status: string;
  onSearch: (q: string) => void;
  onStatus: (status: string) => void;
}) {
  return (
    <form
      role="search"
      className="flex flex-wrap gap-2"
      onSubmit={(e) => {
        e.preventDefault();
        const q = new FormData(e.currentTarget).get("q");
        onSearch(String(q ?? "").trim());
      }}
    >
      <input
        name="q"
        type="search"
        aria-label={searchLabel}
        placeholder={searchLabel}
        className={cn(control, "min-w-0 flex-1 sm:max-w-xs")}
      />
      <select
        name="status"
        aria-label="Status"
        className={cn(control, "capitalize")}
        value={status}
        onChange={(e) => onStatus(e.target.value)}
      >
        <option value="">All statuses</option>
        {statuses.map((s) => (
          <option key={s} value={s}>
            {s}
          </option>
        ))}
      </select>
      <Button type="submit" variant="outline" size="sm">
        Search
      </Button>
    </form>
  );
}

export function Pager({
  total,
  page,
  pageSize,
  onPage,
}: {
  total: number;
  page: number;
  pageSize: number;
  onPage: (page: number) => void;
}) {
  const pages = Math.max(1, Math.ceil(total / pageSize));
  return (
    <div className="flex items-center justify-end gap-3 text-[13px] text-muted">
      <span>
        {total} total · page {page} of {pages}
      </span>
      <Button variant="outline" size="sm" disabled={page <= 1} onClick={() => onPage(page - 1)}>
        Previous
      </Button>
      <Button variant="outline" size="sm" disabled={page >= pages} onClick={() => onPage(page + 1)}>
        Next
      </Button>
    </div>
  );
}

export function SuspensionBanner({
  at,
  by,
  reason,
}: {
  at: string | null;
  by?: string | null;
  reason: string | null;
}) {
  return (
    <div role="status" className="rounded-lg bg-danger-bg px-3.5 py-2.5 text-[13px] text-danger-fg">
      <p className="font-semibold">
        Suspended{at ? ` on ${shortDate(at)}` : ""}
        {by ? ` by ${by}` : ""}
      </p>
      {reason && <p className="whitespace-pre-wrap break-words">Reason: {reason}</p>}
    </div>
  );
}
