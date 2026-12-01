"use client";

import Link from "next/link";
import { CalendarCheck } from "lucide-react";

import { buttonClasses } from "@/components/ui/button";
import type { CreatedFinancialYear } from "@/lib/api/types";
import { useCan } from "@/lib/auth/use-can";
import { formatDisplayDate } from "@/lib/utils";

export const SET_UP_BOOKS_HREF = "/settings?tab=financial-years";

/**
 * What to do when the company has no financial year for the job at hand: a
 * link to Settings → Financial years for `periods:manage`, else who to ask.
 */
export function SetUpBooksHint({ what }: { what: string }) {
  const canManage = useCan("periods:manage");
  return (
    <p className="rounded-lg bg-surface-muted px-4 py-3 text-[13px] text-muted">
      This company has no financial year {what}.{" "}
      {canManage ? (
        <>
          <Link
            href={SET_UP_BOOKS_HREF}
            className="font-medium text-brand hover:underline"
          >
            Set up books
          </Link>{" "}
          in Settings, then come back.
        </>
      ) : (
        "Ask your admin to set up the books."
      )}
    </p>
  );
}

const show = (iso: string) => formatDisplayDate(iso) || iso;

/** Onboarding's last step: the year K3 created with the company (or none). */
export function BooksReady({
  year,
  onContinue,
}: {
  year: CreatedFinancialYear | null;
  onContinue: () => void;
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
          className={buttonClasses("outline")}
        >
          {year ? "Enter opening balances" : "Set up books"}
        </Link>
        <button
          type="button"
          onClick={onContinue}
          className={buttonClasses("primary")}
        >
          Go to the inbox
        </button>
      </div>
    </div>
  );
}
