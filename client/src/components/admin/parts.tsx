"use client";

/** Shared pieces of the platform admin screens (plan 0023). */
import Link from "next/link";
import { useRouter } from "next/navigation";
import { ArrowLeft, ChevronLeft, ChevronRight, Search, ShieldCheck } from "lucide-react";
import type { LucideIcon } from "lucide-react";

import { Button, buttonClasses } from "@/components/ui/button";
import { cn } from "@/lib/utils";

export const card =
  "overflow-x-auto rounded-[var(--radius)] border border-border bg-surface shadow-[var(--shadow-card)]";
export const headRow =
  "border-b border-border bg-surface-2/60 text-left text-[11.5px] uppercase tracking-wide text-muted-2";
export const th = "px-4 py-3 font-semibold";
export const td = "px-4 py-3 align-middle";
export const bodyRow = "border-b border-line-soft last:border-0";
/** A row that opens its record: hover tint + pointer. */
export const linkRow = cn(bodyRow, "cursor-pointer transition-colors hover:bg-brand-subtle/40");

/** Page heading with an optional one-line description and actions on the right. */
export function PageTitle({
  title,
  description,
  back,
  children,
}: {
  title: React.ReactNode;
  description?: React.ReactNode;
  /** a "back to the list" link above the title */
  back?: { href: string; label: string };
  /** actions on the right */
  children?: React.ReactNode;
}) {
  return (
    <div className="space-y-2">
      {back && (
        <Link
          href={back.href}
          className="inline-flex items-center gap-1.5 text-[13px] font-medium text-muted transition-colors hover:text-fg"
        >
          <ArrowLeft className="size-4" />
          {back.label}
        </Link>
      )}
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <h1 className="font-display text-[25px] font-semibold leading-tight">{title}</h1>
          {description && (
            <p className="mt-1 max-w-[70ch] text-[14px] text-muted">{description}</p>
          )}
        </div>
        {children && <div className="flex flex-wrap items-center gap-2">{children}</div>}
      </div>
    </div>
  );
}

/** A white card with a title row, for a section of a detail page. */
export function Section({
  title,
  description,
  aside,
  children,
  flush,
}: {
  title: React.ReactNode;
  description?: React.ReactNode;
  aside?: React.ReactNode;
  children: React.ReactNode;
  /** no inner padding (a table fills the card) */
  flush?: boolean;
}) {
  return (
    <section className={card}>
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border px-5 py-3.5">
        <div>
          <h2 className="font-display text-[16px] font-semibold">{title}</h2>
          {description && <p className="text-[12.5px] text-muted">{description}</p>}
        </div>
        {aside}
      </div>
      <div className={flush ? undefined : "p-5"}>{children}</div>
    </section>
  );
}

const initialsOf = (name: string) =>
  name
    .split(/[\s@.]+/)
    .filter(Boolean)
    .map((p) => p[0])
    .slice(0, 2)
    .join("")
    .toUpperCase() || "?";

/** Round initials badge for a person; a rounded square for an organization. */
export function Avatar({
  name,
  kind = "user",
  size = "md",
}: {
  name: string;
  kind?: "user" | "org";
  size?: "md" | "lg";
}) {
  return (
    <span
      aria-hidden
      className={cn(
        "grid shrink-0 place-items-center font-bold",
        kind === "user" ? "rounded-full bg-dr-soft text-dr" : "rounded-lg bg-brand-subtle text-brand-subtle-fg",
        size === "lg" ? "size-12 text-[16px]" : "size-8 text-[12px]"
      )}
    >
      {initialsOf(name)}
    </span>
  );
}

/** Name + secondary line with an avatar, for the first cell of a row. */
export function Identity({
  name,
  sub,
  kind = "user",
  badge,
}: {
  name: string;
  sub?: React.ReactNode;
  kind?: "user" | "org";
  badge?: React.ReactNode;
}) {
  return (
    <div className="flex min-w-0 items-center gap-3">
      <Avatar name={name} kind={kind} />
      <div className="min-w-0">
        <div className="flex flex-wrap items-center gap-1.5">
          <span className="truncate font-medium text-fg">{name}</span>
          {badge}
        </div>
        {sub && <div className="truncate text-[12px] text-muted">{sub}</div>}
      </div>
    </div>
  );
}

export function AdminBadge() {
  return (
    <span className="inline-flex items-center gap-1 whitespace-nowrap rounded-full bg-fg px-2 py-0.5 text-[10.5px] font-semibold text-surface">
      <ShieldCheck className="size-3" /> Platform admin
    </span>
  );
}

const STATUS_TONE: Record<string, string> = {
  active: "bg-success-bg text-success-fg",
  accepted: "bg-success-bg text-success-fg",
  invited: "bg-warning-bg text-warning-fg",
  pending: "bg-warning-bg text-warning-fg",
  queued: "bg-warning-bg text-warning-fg",
  processing: "bg-warning-bg text-warning-fg",
  suspended: "bg-danger-bg text-danger-fg",
  disabled: "bg-danger-bg text-danger-fg",
  revoked: "bg-danger-bg text-danger-fg",
  failed: "bg-danger-bg text-danger-fg",
};

export function Status({ status }: { status: string }) {
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1.5 whitespace-nowrap rounded-full px-2.5 py-0.5 text-[11.5px] font-semibold capitalize",
        STATUS_TONE[status] ?? "bg-surface-muted text-muted"
      )}
    >
      <span aria-hidden className="size-1.5 rounded-full bg-current" />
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
  "h-9 rounded-lg border border-border bg-surface px-3 text-[13.5px] text-fg focus:border-brand focus:outline-none focus:ring-2 focus:ring-brand-tint";

/** Search (on Enter or the button) and a status filter; either change goes back to page 1. */
export function ListFilters({
  searchLabel,
  statuses,
  status,
  onSearch,
  onStatus,
  summary,
}: {
  searchLabel: string;
  statuses: string[];
  status: string;
  onSearch: (q: string) => void;
  onStatus: (status: string) => void;
  /** e.g. "12 users" on the right */
  summary?: React.ReactNode;
}) {
  return (
    <form
      role="search"
      className="flex flex-wrap items-center gap-2"
      onSubmit={(e) => {
        e.preventDefault();
        const q = new FormData(e.currentTarget).get("q");
        onSearch(String(q ?? "").trim());
      }}
    >
      <div className="relative min-w-0 basis-full sm:max-w-sm sm:flex-1 sm:basis-auto">
        <Search
          aria-hidden
          className="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-muted-2"
        />
        <input
          name="q"
          type="search"
          aria-label={searchLabel}
          placeholder={searchLabel}
          className={cn(control, "w-full pl-9")}
        />
      </div>
      <select
        name="status"
        aria-label="Status"
        className={control}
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
      <Button type="submit" variant="outline" size="sm" className="h-9">
        Search
      </Button>
      {summary && <span className="ml-auto text-[13px] text-muted">{summary}</span>}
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
  if (pages <= 1)
    return <p className="text-right text-[13px] text-muted">{total} total</p>;
  return (
    <div className="flex items-center justify-end gap-2 text-[13px] text-muted">
      <span className="mr-1">
        {total} total · page {page} of {pages}
      </span>
      <Button variant="outline" size="sm" disabled={page <= 1} onClick={() => onPage(page - 1)}>
        <ChevronLeft className="size-4" />
        Previous
      </Button>
      <Button variant="outline" size="sm" disabled={page >= pages} onClick={() => onPage(page + 1)}>
        Next
        <ChevronRight className="size-4" />
      </Button>
    </div>
  );
}

/** Centered icon + message for an empty table or list. */
export function EmptyState({
  icon: Icon,
  title,
  hint,
  colSpan,
}: {
  icon: LucideIcon;
  title: string;
  hint?: string;
  /** render as a table row spanning this many columns */
  colSpan?: number;
}) {
  const body = (
    <div className="grid place-items-center gap-1.5 px-4 py-12 text-center">
      <span className="grid size-10 place-items-center rounded-full bg-surface-muted text-muted-2">
        <Icon className="size-5" />
      </span>
      <p className="text-[13.5px] font-medium text-fg">{title}</p>
      {hint && <p className="max-w-sm text-[12.5px] text-muted">{hint}</p>}
    </div>
  );
  return colSpan ? (
    <tr>
      <td colSpan={colSpan}>{body}</td>
    </tr>
  ) : (
    body
  );
}

/** "View" as a real button (a link styled as one). Clicks don't bubble to the row. */
export function ViewButton({ href, label = "View" }: { href: string; label?: string }) {
  return (
    <Link
      href={href}
      onClick={(e) => e.stopPropagation()}
      className={buttonClasses("outline", "sm")}
    >
      {label}
      <ChevronRight className="size-4" />
    </Link>
  );
}

/** Opens a record when its row is clicked anywhere outside a control. */
export function useRowLink() {
  const router = useRouter();
  return (href: string) => ({
    onClick: (e: React.MouseEvent) => {
      if ((e.target as HTMLElement).closest("a,button,input,select,textarea")) return;
      router.push(href);
    },
    className: linkRow,
  });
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
    <div
      role="status"
      className="flex gap-3 rounded-[var(--radius)] border border-danger-fg/20 bg-danger-bg px-4 py-3 text-[13px] text-danger-fg"
    >
      <span aria-hidden className="mt-1 size-2 shrink-0 rounded-full bg-current" />
      <div className="min-w-0">
        <p className="font-semibold">
          Suspended{at ? ` on ${shortDate(at)}` : ""}
          {by ? ` by ${by}` : ""}
        </p>
        {reason && <p className="whitespace-pre-wrap break-words">Reason: {reason}</p>}
      </div>
    </div>
  );
}

/** A small "label: value" fact for a detail header. */
export function Fact({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="min-w-0">
      <dt className="text-[11.5px] font-medium uppercase tracking-wide text-muted-2">{label}</dt>
      <dd className="mt-0.5 truncate text-[13.5px] font-medium text-fg">{children}</dd>
    </div>
  );
}
