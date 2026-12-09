"use client";

import { TriangleAlert } from "lucide-react";

import { EmptyPanel, ErrorPanel, TableSkeleton } from "@/components/books/page-parts";
import { gstr1XlsxUrl, GSTR1_SECTIONS } from "@/lib/api";
import {
  GSTR1_TITLES,
  gstr1Columns,
  sectionTotals,
} from "@/lib/gst";
import { useGstr1 } from "@/lib/gst-queries";
import { statementRefusal } from "@/lib/masters";

import { GstTable, XlsxLink } from "./parts";

export function Gstr1Tab({ period }: { period: string }) {
  const q = useGstr1(period);
  const refusal = statementRefusal(q.error);
  if (refusal)
    return (
      <EmptyPanel icon={TriangleAlert} title="Can't show GSTR-1">
        {refusal}
      </EmptyPanel>
    );
  if (q.isError) return <ErrorPanel what="GSTR-1" onRetry={() => q.refetch()} />;
  if (q.isLoading || !q.data) return <TableSkeleton rows={8} />;
  const d = q.data;
  return (
    <div className="divide-y divide-border">
      <div className="flex flex-wrap items-center justify-between gap-2 px-4 py-3 print:hidden">
        <p className="text-[13px] text-muted">
          Outward supplies from posted sales and notes
          {d.company_gstin && (
            <>
              {" "}
              · GSTIN <span className="font-mono text-fg">{d.company_gstin}</span>
            </>
          )}
        </p>
        <XlsxLink href={gstr1XlsxUrl(period)} label="GSTR-1 Excel" />
      </div>
      {GSTR1_SECTIONS.map((s) => {
        const rows = d.sections?.[s] ?? [];
        const cols = gstr1Columns(s, rows);
        const t = sectionTotals(d, s, rows);
        return (
          <GstTable
            key={s}
            id={s}
            title={GSTR1_TITLES[s]}
            cols={cols}
            rows={rows}
            totals={t as Record<string, string | undefined> | null}
          />
        );
      })}
    </div>
  );
}
