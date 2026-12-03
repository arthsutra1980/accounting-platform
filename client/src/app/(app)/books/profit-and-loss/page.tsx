"use client";

import { Suspense } from "react";

import { readRangeParams } from "@/components/reports/params";
import { ProfitAndLossView } from "@/components/reports/profit-and-loss";
import { useReportParams } from "@/components/reports/use-report-params";

function ProfitAndLossRoute() {
  const [params, setParams] = useReportParams(readRangeParams);
  return <ProfitAndLossView params={params} onChange={setParams} />;
}

export default function ProfitAndLossPage() {
  return (
    <Suspense>
      <ProfitAndLossRoute />
    </Suspense>
  );
}
