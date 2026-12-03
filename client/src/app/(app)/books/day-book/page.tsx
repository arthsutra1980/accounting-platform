"use client";

import { Suspense } from "react";

import { DayBookView } from "@/components/reports/day-book";
import { readDayBookParams } from "@/components/reports/params";
import { useReportParams } from "@/components/reports/use-report-params";

function DayBookRoute() {
  const [params, setParams] = useReportParams(readDayBookParams);
  return <DayBookView params={params} onChange={setParams} />;
}

export default function DayBookPage() {
  return (
    <Suspense>
      <DayBookRoute />
    </Suspense>
  );
}
