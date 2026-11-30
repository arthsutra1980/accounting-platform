import { Loader2 } from "lucide-react";

import { DocumentPill } from "@/components/inbox/status-pill";
import type { DocumentRow } from "@/lib/api/auth-types";
import type { DocumentDetail } from "@/lib/api/types";
import {
  confidencePercent,
  isInFlight,
  LOW_CONFIDENCE,
  needsMastersCheck,
  rowIndicators,
  statusMeta,
} from "@/lib/inbox";
import { useDocumentDetail } from "@/lib/inbox-queries";
import { cn, formatInr } from "@/lib/utils";

/** The file chip. The list carries no direction, so there is no IN/OUT. */
function chipText(d: DocumentRow): string {
  if (d.kind === "gstr2a") return "2A";
  return statusMeta(d.status).pane === "pending" ? "NEW" : "DOC";
}

/**
 * A list row. The list payload has no new-party flag, so a row still to be
 * booked reads its detail — the same cached query the detail panel uses,
 * refetched only when the row's version changes.
 */
export function InboxRow({
  companyId,
  doc,
  selected,
  onSelect,
}: {
  companyId: string;
  doc: DocumentRow;
  selected: boolean;
  onSelect: () => void;
}) {
  const { data } = useDocumentDetail(companyId, doc, needsMastersCheck(doc));
  return (
    <InboxRowView
      doc={doc}
      detail={needsMastersCheck(doc) ? data : undefined}
      selected={selected}
      onSelect={onSelect}
    />
  );
}

export function InboxRowView({
  doc: d,
  detail,
  selected,
  onSelect,
}: {
  doc: DocumentRow;
  detail?: Pick<DocumentDetail, "invoices">;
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
  const { party, newItem } = rowIndicators(detail);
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
          {(meta.length > 0 || party || newItem) && (
            <span className="block truncate text-xs text-muted">
              {meta.join(" · ")}
              {party && (
                <>
                  {meta.length > 0 && " · "}
                  {party === "new" ? (
                    <b
                      className="font-semibold text-brand"
                      data-indicator="new-party"
                      title="Its ledger is created when you approve & post"
                    >
                      new party
                    </b>
                  ) : (
                    <span data-indicator="known-party">known party</span>
                  )}
                </>
              )}
              {newItem && (
                <span
                  data-indicator="new-item"
                  title="No stock masters yet: stock is deferred, so no stock item is created"
                >
                  {meta.length > 0 || party ? " + " : ""}new item
                </span>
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
