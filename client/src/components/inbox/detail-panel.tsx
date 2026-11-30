"use client";

import { DocumentStatusPill } from "@/components/inbox/status-pill";
import type { DocumentRow } from "@/lib/api/auth-types";
import type { DocumentDetail } from "@/lib/api/types";
import { useDocumentDetail } from "@/lib/inbox-queries";
import { formatInr } from "@/lib/utils";

/** Why a failed or duplicate document stopped, from its stored reading. */
export function stopReason(detail: DocumentDetail): string | null {
  return (
    detail.duplicate?.reason ??
    detail.extraction?.invoices
      ?.flatMap((i) => i.exceptions ?? [])
      .find((e) => e.severity === "error")?.message ??
    null
  );
}

function StopNote({
  companyId,
  doc,
}: {
  companyId: string | null;
  doc: DocumentRow;
}) {
  const duplicate = doc.status === "rejected_duplicate";
  const { data, isLoading } = useDocumentDetail(companyId, doc.id, true);
  const original = data?.duplicate?.original_filename;
  return (
    <div
      role="alert"
      className="rounded-[10px] border border-danger-fg/25 bg-danger-bg px-4 py-3 text-[13px] text-danger-fg"
    >
      <p className="font-semibold">
        {duplicate
          ? "Rejected as a duplicate"
          : "This file couldn't be processed"}
      </p>
      <p className="mt-0.5">
        {isLoading
          ? "Loading the reason…"
          : ((data && stopReason(data)) ?? "No reason is available.")}
      </p>
      {original && <p className="mt-0.5">Original file: {original}</p>}
    </div>
  );
}

/** The right-hand panel. The lifecycle stepper is not built yet (plan 0008). */
export function DetailPanel({
  companyId,
  doc,
}: {
  companyId: string | null;
  doc: DocumentRow;
}) {
  const facts: [string, React.ReactNode][] = [
    ["Status", <DocumentStatusPill key="s" status={doc.status} />],
    ["Type", doc.kind === "gstr2a" ? "GSTR-2A" : "Invoice"],
    ["Party", doc.party_name ?? "—"],
    [
      "Invoice",
      <span key="n" className="font-mono">
        {doc.invoice_number ?? "—"}
        {doc.invoice_count > 1 && ` (+${doc.invoice_count - 1} more)`}
      </span>,
    ],
    ["Total", formatInr(doc.total)],
    [
      "Added",
      doc.created_at
        ? new Date(doc.created_at).toLocaleString("en-IN", {
            dateStyle: "medium",
            timeStyle: "short",
          })
        : "—",
    ],
  ];

  return (
    <div className="space-y-3">
      <div className="rounded-[var(--radius)] border border-border bg-surface p-[18px] shadow-[var(--shadow-card)]">
        <h3 className="mb-3 break-words font-display text-[15px] font-semibold">
          {doc.filename}
        </h3>
        <dl className="grid grid-cols-[max-content_minmax(0,1fr)] gap-x-4 gap-y-1.5 text-[13.5px]">
          {facts.map(([label, value]) => (
            <div key={label} className="contents">
              <dt className="text-muted">{label}</dt>
              <dd className="break-words">{value}</dd>
            </div>
          ))}
        </dl>
      </div>
      {(doc.status === "failed" || doc.status === "rejected_duplicate") && (
        <StopNote key={doc.id} companyId={companyId} doc={doc} />
      )}
    </div>
  );
}
