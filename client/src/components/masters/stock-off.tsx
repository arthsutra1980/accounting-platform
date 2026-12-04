"use client";

import Link from "next/link";
import { Package } from "lucide-react";

import { EmptyPanel } from "@/components/books/page-parts";
import { useCan } from "@/lib/auth/use-can";

/** The "stock is off for this company" panel of the Items screens. */
export function StockOff({ what, note }: { what: string; note?: string }) {
  const canManageCompany = useCan("org:manage");
  return (
    <EmptyPanel icon={Package} title="Stock is turned off for this company">
      {canManageCompany ? (
        <>
          Turn it on in{" "}
          <Link
            href="/settings?tab=company"
            className="font-medium text-brand hover:underline"
          >
            Settings → Company
          </Link>{" "}
          to keep stock {what}.
        </>
      ) : (
        `Ask an admin to turn it on in Settings → Company to keep stock ${what}.`
      )}
      {note && ` ${note}`}
    </EmptyPanel>
  );
}
