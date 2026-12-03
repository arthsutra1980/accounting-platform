"use client";

import { Search } from "lucide-react";

import { SetUpBooksHint } from "@/components/settings/books-hints";
import type { FinancialYear } from "@/lib/api/types";
import { formatNet, netSide } from "@/lib/money";
import { cn } from "@/lib/utils";

export const SELECT =
  "h-9 rounded-lg border border-border bg-surface px-2.5 text-[13px] font-semibold text-fg focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring";

/**
 * FY picker. "" = the server's current FY (M1/M2/M7 default), so it always has
 * an option for it (conventions: a controlled select needs one per value).
 */
export function FySelect({
  years,
  value,
  onChange,
}: {
  years: FinancialYear[];
  value: string;
  onChange: (fyId: string) => void;
}) {
  return (
    <select
      aria-label="Financial year"
      name="fy"
      value={value}
      onChange={(e) => onChange(e.target.value)}
      className={SELECT}
    >
      <option value="">Current year</option>
      {years.map((y) => (
        <option key={y.id} value={y.id}>
          {y.label}
        </option>
      ))}
    </select>
  );
}

export function SearchBox({
  value,
  onChange,
  placeholder,
  label = "Search",
  maxLength,
}: {
  value: string;
  onChange: (v: string) => void;
  placeholder: string;
  label?: string;
  maxLength?: number;
}) {
  return (
    <label className="relative block min-w-[200px] flex-1 sm:max-w-xs">
      <span className="sr-only">{label}</span>
      <Search className="pointer-events-none absolute left-2.5 top-1/2 size-4 -translate-y-1/2 text-muted-2" />
      <input
        name="search"
        type="search"
        value={value}
        placeholder={placeholder}
        maxLength={maxLength}
        onChange={(e) => onChange(e.target.value)}
        className="h-9 w-full rounded-lg border border-border bg-surface pl-8 pr-2.5 text-[13.5px] text-fg focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
      />
    </label>
  );
}

/** A signed server net as "₹50,000.00 Dr" / "Nil", coloured by side. */
export function Net({
  value,
  className,
}: {
  value: string | null | undefined;
  className?: string;
}) {
  const side = netSide(value);
  return (
    <span
      className={cn(
        "tabular whitespace-nowrap",
        side === "dr" && "text-dr",
        side === "cr" && "text-cr",
        !side && "text-muted-2",
        className
      )}
    >
      {formatNet(value)}
    </span>
  );
}

export const PILL =
  "inline-flex items-center whitespace-nowrap rounded-full px-2.5 py-0.5 text-xs font-medium";

/** The 0010 "no financial year" hint, framed for a Masters screen. */
export function NoYear({ what }: { what: string }) {
  return (
    <div className="p-4">
      <SetUpBooksHint what={what} />
    </div>
  );
}

export const TH = "px-4 py-3 font-semibold";
export const THEAD_ROW =
  "border-b border-border text-left text-[12px] uppercase tracking-wide text-muted-2";
