"use client";

import { LifecycleStepper } from "@/components/inbox/lifecycle-stepper";
import {
  ExtractedFields,
  LinkedVouchers,
  MastersNote,
} from "@/components/inbox/reading-panel";
import { DocumentStatusPill } from "@/components/inbox/status-pill";
import { Skeleton } from "@/components/ui/skeleton";
import type { DocumentRow } from "@/lib/api/auth-types";
import type { DocumentDetail } from "@/lib/api/types";
import { useDocumentDetail } from "@/lib/inbox-queries";
import { deriveLifecycle } from "@/lib/lifecycle";

const PANEL =
  "rounded-[var(--radius)] border border-border bg-surface p-[18px] shadow-[var(--shadow-card)]";

/** The right-hand panel: fields, masters note and lifecycle. Display only. */
export function DetailPanel({
  companyId,
  doc,
}: {
  companyId: string | null;
  doc: DocumentRow;
}) {
  const { data, isError, refetch } = useDocumentDetail(companyId, doc);
  return (
    <DetailView
      doc={doc}
      detail={data}
      failed={isError}
      onRetry={() => refetch()}
    />
  );
}

export function DetailView({
  doc,
  detail,
  failed,
  onRetry,
}: {
  doc: DocumentRow;
  detail: DocumentDetail | undefined;
  failed: boolean;
  onRetry: () => void;
}) {
  // a masters note only makes sense while something can still be booked
  const stopped =
    detail?.status === "failed" || detail?.status === "rejected_duplicate";
  return (
    <div className="space-y-3">
      <div className={PANEL}>
        <div className="mb-3 flex flex-wrap items-start justify-between gap-2">
          <h3 className="min-w-0 break-words font-display text-[15px] font-semibold">
            {doc.filename}
          </h3>
          <DocumentStatusPill status={doc.status} />
        </div>
        {detail ? (
          <>
            {detail.invoices.length > 0 ? (
              <ExtractedFields invoices={detail.invoices} />
            ) : (
              <p className="text-[13px] text-muted">
                No fields have been read from this file.
              </p>
            )}
            <LinkedVouchers vouchers={detail.vouchers} />
          </>
        ) : failed ? (
          <p role="alert" className="text-[13px] text-danger-fg">
            Couldn&apos;t load this document.{" "}
            <button type="button" onClick={onRetry} className="underline">
              Try again
            </button>
          </p>
        ) : (
          <div role="status" aria-label="Loading document" className="space-y-2">
            <Skeleton className="h-4 w-2/3" />
            <Skeleton className="h-4 w-1/2" />
            <Skeleton className="h-4 w-3/4" />
          </div>
        )}
      </div>
      {detail && (
        <>
          {!stopped && <MastersNote invoices={detail.invoices} />}
          <LifecycleStepper stages={deriveLifecycle(detail)} />
        </>
      )}
    </div>
  );
}
