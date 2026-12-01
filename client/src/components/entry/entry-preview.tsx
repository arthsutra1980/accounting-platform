import { Loader2 } from "lucide-react";

import { Amount } from "@/components/books/amount";
import { BalancedBadge } from "@/components/books/pills";
import type { EntryPreview } from "@/lib/api/types";
import type { PreviewOutcome } from "@/lib/entry";
import { formatDisplayDate } from "@/lib/utils";

/**
 * The server-composed Dr/Cr lines (C4), rendered as-is: no line, side, total or
 * tax figure is computed here (ADR-0027).
 */
export function EntryPreviewTable({ preview }: { preview: EntryPreview }) {
  return (
    <div className="space-y-3">
      <p className="text-[12.5px] text-muted">
        Will post as{" "}
        <b className="text-fg">{preview.voucher_type_name}</b> ·{" "}
        {formatDisplayDate(preview.date) || preview.date} · number assigned on
        posting
      </p>
      <div className="overflow-x-auto rounded-lg border border-border">
        <table className="w-full text-[13px]">
          <thead>
            <tr className="border-b border-border text-left text-[11.5px] uppercase tracking-wide text-muted-2">
              <th className="px-3 py-2 font-semibold">Ledger</th>
              <th className="px-3 py-2 text-right font-semibold">Debit</th>
              <th className="px-3 py-2 text-right font-semibold">Credit</th>
            </tr>
          </thead>
          <tbody>
            {preview.lines.map((line, i) => (
              <tr
                key={`${line.role}-${line.ledger_id ?? line.ledger_name}-${i}`}
                className="border-b border-line-soft last:border-0"
              >
                <td className="px-3 py-2">
                  {line.ledger_name}
                  {line.will_create && (
                    <span className="ml-1.5 text-[11.5px] text-muted">
                      (new ledger)
                    </span>
                  )}
                </td>
                <td className="px-3 py-2 text-right">
                  <Amount value={line.debit} side="dr" />
                </td>
                <td className="px-3 py-2 text-right">
                  <Amount value={line.credit} side="cr" />
                </td>
              </tr>
            ))}
          </tbody>
          <tfoot>
            <tr className="border-t border-border bg-surface-muted font-semibold">
              <td className="px-3 py-2">
                <BalancedBadge balanced={preview.balanced} />
              </td>
              <td className="px-3 py-2 text-right">
                <Amount value={preview.total_debit} />
              </td>
              <td className="px-3 py-2 text-right">
                <Amount value={preview.total_credit} />
              </td>
            </tr>
          </tfoot>
        </table>
      </div>
      {preview.note && (
        <p className="text-[12.5px] text-muted">{preview.note}</p>
      )}
    </div>
  );
}

/** The right-hand "Entry preview" panel for whatever state the intent is in. */
export function EntryPreviewPanel({
  outcome,
  incomplete,
  loading,
}: {
  outcome: PreviewOutcome | undefined;
  incomplete: boolean;
  loading: boolean;
}) {
  if (incomplete)
    return (
      <p className="py-6 text-center text-[13px] text-muted">
        Fill in the entry and the engine will show its balanced Dr/Cr lines
        here.
      </p>
    );
  if (outcome?.kind === "preview")
    return <EntryPreviewTable preview={outcome.preview} />;
  if (outcome?.kind === "refused")
    return (
      <p className="py-6 text-center text-[13px] text-muted">
        No preview — fix the entry first.
      </p>
    );
  return (
    <p className="flex items-center justify-center gap-2 py-6 text-[13px] text-muted">
      {loading && <Loader2 className="size-4 animate-spin" />}
      Building the preview…
    </p>
  );
}
