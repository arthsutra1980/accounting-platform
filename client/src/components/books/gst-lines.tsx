import type { GstLine } from "@/lib/api/types";
import { money } from "@/lib/money";
import { formatGstRate, formatQty } from "@/lib/stock";
import { cn } from "@/lib/utils";

/**
 * Plan 0018 A-C4 `gst_lines`: one row per (rate, HSN), exactly as the server
 * stored or previewed them — nothing here is added up or recomputed.
 */
export function GstLinesTable({
  lines,
  label = "GST lines",
}: {
  lines: GstLine[];
  label?: string;
}) {
  if (lines.length === 0) return null;
  const th = "px-3 py-1.5 font-semibold";
  const td = "px-3 py-1.5 text-right tabular";
  return (
    <div className="overflow-x-auto rounded-lg border border-border">
      <table className="w-full text-[12.5px]" aria-label={label}>
        <thead>
          <tr className="border-b border-border text-left text-[11px] uppercase tracking-wide text-muted-2">
            <th className={th}>HSN/SAC</th>
            <th className={cn(th, "text-right")}>Rate</th>
            <th className={cn(th, "text-right")}>Taxable</th>
            <th className={cn(th, "text-right")}>IGST</th>
            <th className={cn(th, "text-right")}>CGST</th>
            <th className={cn(th, "text-right")}>SGST</th>
            <th className={cn(th, "text-right")}>Cess</th>
            <th className={cn(th, "text-right")}>Qty</th>
          </tr>
        </thead>
        <tbody>
          {lines.map((l) => (
            <tr
              key={l.line_no}
              data-gst-line
              className="border-b border-line-soft last:border-0"
            >
              <td className="px-3 py-1.5">{l.hsn_sac ?? "—"}</td>
              <td className={td}>{formatGstRate(l.gst_rate)}</td>
              <td className={td}>{money(l.taxable_value).formatted}</td>
              <td className={td}>{money(l.igst).formatted}</td>
              <td className={td}>{money(l.cgst).formatted}</td>
              <td className={td}>{money(l.sgst).formatted}</td>
              <td className={td}>{money(l.cess).formatted}</td>
              <td className={cn(td, "whitespace-nowrap")}>
                {l.qty ? `${formatQty(l.qty)} ${l.uqc ?? ""}`.trim() : "—"}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
