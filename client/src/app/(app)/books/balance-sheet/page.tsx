"use client";

import { Suspense } from "react";

import { BalanceSheetView } from "@/components/reports/balance-sheet";
import { readAsOfParams } from "@/components/reports/params";
import { useReportParams } from "@/components/reports/use-report-params";

function BalanceSheetRoute() {
  const [params, setParams] = useReportParams(readAsOfParams);
  return <BalanceSheetView params={params} onChange={setParams} />;
}

export default function BalanceSheetPage() {
  return (
    <Suspense>
      <BalanceSheetRoute />
    </Suspense>
  );
}
