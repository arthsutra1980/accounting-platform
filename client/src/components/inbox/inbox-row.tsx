import { Loader2 } from "lucide-react";

import { DocumentStatusPill } from "@/components/inbox/status-pill";
import type { DocumentRow } from "@/lib/api/auth-types";
import { isInFlight, statusMeta } from "@/lib/inbox";
import { cn, formatInr } from "@/lib/utils";

/** The file chip. The list carries no direction, so there is no IN/OUT. */
function chipText(d: DocumentRow): string {
  if (d.kind === "gstr2a") return "2A";
  return statusMeta(d.status).pane === "pending" ? "NEW" : "DOC";
}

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
          {meta.length > 0 && (
            <span className="block truncate text-xs text-muted">
              {meta.join(" · ")}
            </span>
          )}
        </span>
        <DocumentStatusPill status={d.status} />
      </button>
    </li>
  );
}
