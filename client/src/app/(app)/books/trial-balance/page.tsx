"use client";

import Link from "next/link";
import { useState } from "react";
import { Scale } from "lucide-react";

import {
  BooksHeader,
  Card,
  EmptyPanel,
  ErrorPanel,
  NoCompany,
  TableSkeleton,
} from "@/components/books/page-parts";
import { BalancedBadge } from "@/components/books/pills";
import { TrialBalanceTable } from "@/components/books/trial-balance-table";
import { buttonClasses } from "@/components/ui/button";
import { useAuth } from "@/lib/auth/auth-context";
import { defaultFinancialYear } from "@/lib/books";
import { useFinancialYears, useTrialBalance } from "@/lib/books-queries";
import { todayIso } from "@/lib/utils";

export default function TrialBalancePage() {
  const { activeCompany } = useAuth();
  const years = useFinancialYears();
  const [picked, setPicked] = useState<string | null>(null);

  // a picked year from another company isn't in this list, so it is ignored
  const year =
    years.data?.find((y) => y.id === picked) ??
    defaultFinancialYear(years.data ?? [], todayIso());
  const report = useTrialBalance(year?.id ?? null);

  const empty = (
    <EmptyPanel
      icon={Scale}
      title="Nothing posted yet"
      action={
        <Link href="/books/vouchers" className={buttonClasses("outline", "sm")}>
          Go to vouchers
        </Link>
      }
    >
      The trial balance is built only from posted vouchers. Book a document from
      the inbox, then post its draft.
    </EmptyPanel>
  );

  let body: React.ReactNode;
  if (!activeCompany) body = <NoCompany />;
  else if (years.isError)
    body = (
      <ErrorPanel what="the financial years" onRetry={() => years.refetch()} />
    );
  else if (report.isError)
    body = (
      <ErrorPanel what="the trial balance" onRetry={() => report.refetch()} />
    );
  else if (years.isLoading || report.isLoading) body = <TableSkeleton rows={6} />;
  else if (!report.data || report.data.lines.length === 0) body = empty;
  else body = <TrialBalanceTable report={report.data} />;

  const hasLines = !!report.data && report.data.lines.length > 0;

  return (
    <div className="space-y-6">
      <BooksHeader
        title={
          <>
            Trial balance
            {hasLines && <BalancedBadge balanced={report.data!.balanced} />}
          </>
        }
        aside={
          years.data && years.data.length > 0 ? (
            <select
              aria-label="Financial year"
              value={year?.id ?? ""}
              onChange={(e) => setPicked(e.target.value)}
              className="h-9 rounded-lg border border-border bg-surface px-2.5 text-[13px] font-semibold text-fg focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
            >
              {years.data.map((y) => (
                <option key={y.id} value={y.id}>
                  FY {y.label}
                </option>
              ))}
            </select>
          ) : null
        }
      >
        Net balance of every ledger for{" "}
        <b className="text-fg">{activeCompany?.name ?? "this company"}</b>,
        computed by the accounting engine from posted entries only.
      </BooksHeader>
      <Card>{body}</Card>
    </div>
  );
}
