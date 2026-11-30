"use client";

import { useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { toast } from "sonner";

import { EditOcrModal } from "@/components/inbox/edit-ocr-modal";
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
import { canEditReading } from "@/lib/ocr-edit";

const PANEL =
  "rounded-[var(--radius)] border border-border bg-surface p-[18px] shadow-[var(--shadow-card)]";

/** The right-hand panel: fields, masters note, lifecycle and Edit OCR. */
export function DetailPanel({
  companyId,
  doc,
}: {
  companyId: string | null;
  doc: DocumentRow;
}) {
  const { data, isError, isPlaceholderData, refetch } = useDocumentDetail(
    companyId,
    doc
  );
  const qc = useQueryClient();
  // a snapshot: a poll landing mid-edit must not change what is being edited
  const [editing, setEditing] = useState<DocumentDetail | null>(null);
  // never edit over a previous version still on screen while the new one loads
  const editable = !!data && !isPlaceholderData && canEditReading(data);
  return (
    <>
      <DetailView
        doc={doc}
        detail={data}
        failed={isError}
        onRetry={() => refetch()}
        onEdit={editable ? () => setEditing(data) : undefined}
      />
      {editing?.id === doc.id && (
        <EditOcrModal
          detail={editing}
          onClose={() => setEditing(null)}
          onSaved={async () => {
            // the list and this detail both show the reading; reopening reads the saved one
            await qc.invalidateQueries({ queryKey: ["documents"] });
            toast.success("Corrections saved");
            setEditing(null);
          }}
        />
      )}
    </>
  );
}

export function DetailView({
  doc,
  detail,
  failed,
  onRetry,
  onEdit,
}: {
  doc: DocumentRow;
  detail: DocumentDetail | undefined;
  failed: boolean;
  onRetry: () => void;
  /** set only when the reading can be corrected */
  onEdit?: () => void;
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
          <div className="flex items-center gap-2">
            {onEdit && (
              <button
                type="button"
                onClick={onEdit}
                className="rounded-lg border border-border bg-surface px-2.5 py-1 text-[12.5px] font-semibold text-brand hover:bg-brand-tint"
              >
                ✎ Edit OCR
              </button>
            )}
            <DocumentStatusPill status={doc.status} />
          </div>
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
