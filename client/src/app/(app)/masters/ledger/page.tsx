"use client";

import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { Suspense } from "react";

import { LedgerStatementView } from "@/components/masters/ledger-statement";
import {
  readStatementParams,
  statementQuery,
  type StatementParams,
} from "@/lib/masters";

function LedgerRoute() {
  const params = useSearchParams();
  const router = useRouter();
  const pathname = usePathname();
  return (
    <LedgerStatementView
      params={readStatementParams(params)}
      onChange={(next: StatementParams) => {
        const qs = statementQuery(next);
        router.replace(qs ? `${pathname}?${qs}` : pathname, { scroll: false });
      }}
    />
  );
}

export default function LedgerPage() {
  return (
    <Suspense>
      <LedgerRoute />
    </Suspense>
  );
}
