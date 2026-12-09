"use client";

import { Suspense } from "react";

import { GstView } from "@/components/gst/gst-view";
import { useReportParams } from "@/components/reports/use-report-params";
import { readGstParams } from "@/lib/gst";

function GstRoute() {
  const [params, setParams] = useReportParams(readGstParams);
  return <GstView params={params} onChange={setParams} />;
}

export default function GstPage() {
  return (
    <Suspense>
      <GstRoute />
    </Suspense>
  );
}
