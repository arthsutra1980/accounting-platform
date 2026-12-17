"use client";

/** Shared pieces of the platform admin screens (plan 0023). */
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
