import { Loader2 } from "lucide-react";

import { DocumentPill } from "@/components/inbox/status-pill";
import type { DocumentRow } from "@/lib/api/auth-types";
import {
  confidencePercent,
  inboxPane,
  isInFlight,
  LOW_CONFIDENCE,
  rowIndicators,
} from "@/lib/inbox";
import { cn, formatInr } from "@/lib/utils";

/** The file chip. The list carries no direction, so there is no IN/OUT. */
function chipText(d: DocumentRow): string {
  if (d.kind === "gstr2a") return "2A";
  return inboxPane(d) === "pending" ? "NEW" : "DOC";
}

/**
 * A list row. Everything it shows — the new-party flag included — comes from
 * the list payload: no per-row detail request.
 */
export function InboxRow({
  doc: d,
  selected,
  onSelect,
}: {
  doc: DocumentRow;
  selected: boolean;
  onSelect: () => void;
}) {
  // until the file is read there is no party or number: show its name instead
  const title = d.party_name ?? d.invoice_number;
  const meta = [
    title ? d.filename : null,
    d.total !== null ? formatInr(d.total) : null,
    d.invoice_count > 1 ? `${d.invoice_count} invoices` : null,
  ].filter(Boolean);
  const { party, item } = rowIndicators(d);
  const confidence = confidencePercent(d.confidence);
  const low = confidence !== null && confidence < LOW_CONFIDENCE;

  return (
    <li>
      <button
        type="button"
        onClick={onSelect}
        aria-pressed={selected}
        className={cn(
          "grid w-full grid-cols-[30px_minmax(0,1fr)_auto] items-center gap-3 rounded-[10px] border px-3.5 py-[11px] text-left shadow-[var(--shadow-card)] transition-colors",
          "hover:border-brand focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
          selected ? "border-brand bg-brand-tint" : "border-border bg-surface"
        )}
      >
        <span className="grid h-[34px] w-[30px] place-items-center rounded-[5px] bg-brand-subtle font-mono text-[11px] font-bold text-brand-subtle-fg">
          {isInFlight(d.status) ? (
            <Loader2 className="size-4 animate-spin" aria-hidden />
          ) : (
            chipText(d)
          )}
        </span>
        <span className="min-w-0">
          <span className="block truncate text-[13.5px] font-semibold">
            {d.party_name && d.invoice_number ? (
              <>
                {d.party_name} ·{" "}
                <span className="font-mono">{d.invoice_number}</span>
              </>
            ) : (
              (title ?? d.filename)
            )}
          </span>
          {(meta.length > 0 || party || item) && (
            <span className="block truncate text-xs text-muted">
              {meta.join(" · ")}
              {party && (
                <>
                  {meta.length > 0 && " · "}
                  {party === "new" ? (
                    <b
                      className="font-semibold text-brand"
                      data-indicator="new-party"
                      title="Its ledger is created when the draft is made"
                    >
                      new party
                    </b>
                  ) : (
                    <span data-indicator="known-party">known party</span>
                  )}
                </>
              )}
              {item && (
                <>
                  {(meta.length > 0 || party) && " · "}
                  <b
                    className="font-semibold text-brand"
                    data-indicator="new-item"
                    title="A line needs a stock item — open it to choose or create one"
                  >
                    New item
                  </b>
                </>
              )}
            </span>
          )}
        </span>
        <span className="flex items-center gap-1.5">
          {confidence !== null && (
            <span
              data-indicator="confidence"
              title={
                low
                  ? "Low OCR confidence: check the fields carefully"
                  : "OCR confidence"
              }
              className={cn(
                "rounded-full px-2 py-0.5 font-mono text-[11px] font-semibold",
                low ? "bg-warning-bg text-warning-fg" : "bg-surface-muted text-muted"
              )}
            >
              {low && "⚠ "}
              {confidence}%
            </span>
          )}
          <DocumentPill doc={d} />
        </span>
      </button>
    </li>
  );
}
