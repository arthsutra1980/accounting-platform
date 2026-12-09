"use client";

import { TH, THEAD_ROW } from "@/components/masters/parts";
import { reconRunXlsxUrl, type ReconRun } from "@/lib/api";
import { OUTCOME_LABEL, outcomeCount } from "@/lib/gst-recon";
import { cn, formatDisplayDate } from "@/lib/utils";

import { XlsxLink } from "../parts";

const SOURCE: Record<string, string> = { gstr2a: "GSTR-2A", gstr2b: "GSTR-2B" };

/** Runs for the period, newest first (D-C6). */
export function RunsList({
  runs,
  selected,
  onSelect,
}: {
  runs: ReconRun[];
  selected: string;
  onSelect: (id: string) => void;
}) {
  if (runs.length === 0)
    return (
      <p data-no-runs className="px-4 py-6 text-[13px] text-muted">
        No reconciliation run for this period yet.
      </p>
    );
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-[13px]" aria-label="Reconciliation runs">
        <thead>
          <tr className={THEAD_ROW}>
            {["Uploaded", "File", "Source", "By", "Result", ""].map((h) => (
              <th key={h} className={cn(TH, "px-3")}>{h}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {runs.map((r) => (
            <tr
              key={r.id}
              data-run={r.id}
              aria-selected={r.id === selected}
              className={cn(
                "border-b border-line-soft",
                r.id === selected && "bg-brand-subtle/40"
              )}
            >
              <td className="px-3 py-2 whitespace-nowrap">
                {formatDisplayDate((r.created_at ?? "").slice(0, 10)) || r.created_at}
              </td>
              <td className="px-3 py-2">{r.file_name}</td>
              <td className="px-3 py-2">{SOURCE[r.source_kind] ?? r.source_kind}</td>
              <td className="px-3 py-2">{r.created_by_name ?? "—"}</td>
              <td className="px-3 py-2 text-muted">
                {(["matched", "suggested", "amount_mismatch", "missing_in_portal", "missing_in_books"] as const)
                  .map((o) => [o, outcomeCount(r.counts, o)] as const)
                  .filter(([, n]) => n !== undefined)
                  .map(([o, n]) => `${n} ${OUTCOME_LABEL[o].toLowerCase()}`)
                  .join(" · ") || "—"}
              </td>
              <td className="px-3 py-2">
                <div className="flex justify-end gap-2">
                  <button
                    type="button"
                    onClick={() => onSelect(r.id)}
                    className="h-8 rounded-lg border border-border bg-surface px-3 text-sm font-medium hover:bg-surface-muted"
                  >
                    {r.id === selected ? "Viewing" : "Open"}
                  </button>
                  <XlsxLink href={reconRunXlsxUrl(r.id)} />
                </div>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
