"use client";

import Link from "next/link";
import { CalendarCheck } from "lucide-react";

import { SET_UP_BOOKS_HREF } from "@/components/settings/books-hints";
import { buttonClasses } from "@/components/ui/button";
import type { CreatedFinancialYear } from "@/lib/api/types";
import { formatDisplayDate } from "@/lib/utils";

const show = (iso: string) => formatDisplayDate(iso) || iso;

/**
 * What a new company starts with: the year created with it (or none). Shown by
 * onboarding's last step and by Add company.
 */
export function BooksReady({
  year,
  onContinue,
  continueLabel = "Go to the inbox",
  linkLabel = "Enter opening balances",
  onLink,
}: {
  year: CreatedFinancialYear | null;
  onContinue: () => void;
  continueLabel?: string;
  /** the opening balances link; without a year it is "Set up books" */
  linkLabel?: string;
  onLink?: () => void;
}) {
  return (
    <div className="space-y-4">
      <div className="flex items-start gap-3">
        <span className="grid size-9 shrink-0 place-items-center rounded-full bg-success-bg text-success-fg">
          <CalendarCheck className="size-5" />
        </span>
        <div>
          <h2 className="font-display text-[17px] font-semibold">
            {year ? "Your books are ready" : "Company created"}
          </h2>
          {year ? (
            <p className="mt-1 text-[13px] text-muted">
              Financial year <b className="text-fg">{year.label}</b> (
              {show(year.start_date)} – {show(year.end_date)}) is open with its
              chart of accounts. You can record entries straight away.
            </p>
          ) : (
            <p className="mt-1 text-[13px] text-muted">
              Set up the books (a financial year) in Settings before recording
              entries.
            </p>
          )}
        </div>
      </div>
      <div className="flex flex-wrap justify-end gap-2">
        <Link
          href={year ? "/settings?tab=opening-balances" : SET_UP_BOOKS_HREF}
          onClick={onLink}
          className={buttonClasses("outline")}
        >
          {year ? linkLabel : "Set up books"}
        </Link>
        <button
          type="button"
          autoFocus
          onClick={onContinue}
          className={buttonClasses("primary")}
        >
          {continueLabel}
        </button>
      </div>
    </div>
  );
}
