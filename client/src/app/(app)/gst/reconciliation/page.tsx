"use client";

import { Suspense } from "react";

import { ReconView } from "@/components/gst/recon/recon-view";
import { useReportParams } from "@/components/reports/use-report-params";
import { readReconParams } from "@/lib/gst-recon";

function ReconRoute() {
  const [params, setParams] = useReportParams(readReconParams);
  return <ReconView params={params} onChange={setParams} />;
}

export default function ReconciliationPage() {
  return (
    <Suspense>
      <ReconRoute />
    </Suspense>
  );
}
