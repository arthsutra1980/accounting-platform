"use client";

import Link from "next/link";
import { useCan } from "@/lib/auth/use-can";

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
