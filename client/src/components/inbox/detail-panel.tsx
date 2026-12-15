"use client";

import { useQueryClient } from "@tanstack/react-query";
import { FileSearch } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { toast } from "sonner";

import { ApproveSteps, DiscardConfirm } from "@/components/inbox/document-actions";
import { LifecycleStepper } from "@/components/inbox/lifecycle-stepper";
import {
  ExtractedFields,
  LinkedVouchers,
  MastersNote,
  PartyMatchNote,
} from "@/components/inbox/reading-panel";
import { OcrEditor } from "@/components/inbox/ocr-editor";
import { OriginalModal } from "@/components/inbox/original-modal";
import { DocumentPill } from "@/components/inbox/status-pill";
import { Skeleton } from "@/components/ui/skeleton";
import type { DocumentRow } from "@/lib/api/auth-types";
import type { DocumentDetail, DocumentOriginal } from "@/lib/api/types";
import { useAuth } from "@/lib/auth/auth-context";
import { can } from "@/lib/auth/permissions";
import { useBridgeDocument } from "@/lib/books-queries";
import {
  actionFailure,
  planActions,
  type ActionPlan,
} from "@/lib/inbox-actions";
import {
  useDiscardDocument,
  useDocumentDetail,
  useRequeueDocument,
} from "@/lib/inbox-queries";
import { deriveLifecycle } from "@/lib/lifecycle";
import { canEditReading, isFixAndRecheck } from "@/lib/ocr-edit";
import type { EditField } from "@/lib/review-issues";

const ACTION =
  "inline-flex items-center gap-1.5 rounded-lg px-2.5 py-1 text-[12.5px] font-semibold disabled:pointer-events-none disabled:opacity-50";
const PRIMARY = `${ACTION} bg-brand text-brand-fg hover:bg-brand-hover`;
const GHOST = `${ACTION} border border-border bg-surface text-brand hover:bg-brand-tint`;
const QUIET = `${ACTION} text-muted hover:bg-surface-muted hover:text-fg`;

const PANEL =
  "rounded-[var(--radius)] border border-border bg-surface p-[18px] shadow-[var(--shadow-card)]";

/** What the page learns while a document is in Edit OCR (plan 0021 focus mode). */
export interface EditingContext {
  original?: DocumentOriginal;
  /** leave the editor (no unsaved-changes prompt: the caller asks first) */
  exit: () => void;
}

/**
 * The right-hand panel: fields, masters note, lifecycle — or, while editing,
 * the OCR editor in place of all of it (the inbox list stays). Mount it keyed
 * by the document, so picking another one starts afresh.
 */
export function DetailPanel({
  companyId,
  doc,
  onDirtyChange,
  onEditingChange,
  onOpenDocument,
  onPin,
  onDiscarded,
}: {
  companyId: string | null;
  doc: DocumentRow;
  /** the editor has unsaved changes (a stable setter) */
  onDirtyChange?: (dirty: boolean) => void;
  /** the editor opened/closed (a stable setter); false again on unmount */
  onEditingChange?: (editing: boolean, ctx?: EditingContext) => void;
  /** select another document (a duplicate's original) */
  onOpenDocument?: (id: string) => void;
  /** keep this document selected while it changes pane (approve, re-queue) */
  onPin?: () => void;
  /** it was discarded: clear the selection */
  onDiscarded?: () => void;
}) {
  const { data, isError, isPlaceholderData, refetch } = useDocumentDetail(
    companyId,
    doc
  );
  const qc = useQueryClient();
  // a snapshot: a poll landing mid-edit must not change what is being edited
  const [editing, setEditing] = useState<{
    detail: DocumentDetail;
    /** where a checklist action sends the reviewer */
    focus?: EditFocus;
  } | null>(null);
  const isEditing = editing?.detail.id === doc.id;
  const editingOriginal = isEditing ? editing.detail.original : undefined;
  const exitEditing = useCallback(() => setEditing(null), []);
  useEffect(() => {
    if (!isEditing) return;
    onEditingChange?.(true, { original: editingOriginal, exit: exitEditing });
    return () => onEditingChange?.(false);
  }, [isEditing, editingOriginal, exitEditing, onEditingChange]);
  const { activeCompany, activeOrg } = useAuth();
  const role = activeCompany?.role ?? activeOrg?.role;
  const bridge = useBridgeDocument();
  const discard = useDiscardDocument(companyId);
  const requeue = useRequeueDocument();
  const [confirmingDiscard, setConfirmingDiscard] = useState(false);
  const busy = bridge.isPending || discard.isPending || requeue.isPending;
  // never act on a previous version still on screen while the new one loads
  const current = !!data && !isPlaceholderData;
  const editable = current && canEditReading(data);
  const plan = current
    ? planActions(data, {
        bridge: can(role, "vouchers:write"),
        write: can(role, "documents:write"),
      })
    : undefined;
  const failure = discard.error
    ? actionFailure(discard.error, "discard")
    : requeue.error
      ? actionFailure(requeue.error, "requeue")
      : null;
  if (editing?.detail.id === doc.id)
    return (
      <OcrEditor
        detail={editing.detail}
        focusInvoice={editing.focus?.invoice}
        focusField={editing.focus?.field}
        onBack={() => setEditing(null)}
        onDirtyChange={onDirtyChange}
        onOpenDocument={onOpenDocument}
        onSaved={async (saved) => {
          // the list and this detail both show the reading; back shows the saved one
          await qc.invalidateQueries({ queryKey: ["documents"] });
          toast.success(
            isFixAndRecheck(editing.detail) && saved.status === "reviewed"
              ? "Re-checked — moved to Review"
              : "Corrections saved"
          );
          setEditing(null);
        }}
      />
    );
  const approve = () => {
    if (busy) return; // no double submit
    onPin?.();
    setConfirmingDiscard(false);
    bridge.mutate(doc.id);
  };
  return (
    <DetailView
      doc={doc}
      detail={data}
      failed={isError}
      onRetry={() => refetch()}
      onEdit={
        editable ? (focus) => setEditing({ detail: data, focus }) : undefined
      }
      companyGstin={activeCompany?.gstin}
      companyId={companyId}
      actions={
        plan && {
          plan,
          busy,
          onApprove: approve,
          onDiscard: () => setConfirmingDiscard(true),
          onRequeue: () => {
            if (busy) return;
            setConfirmingDiscard(false);
            onPin?.();
            requeue.mutate(doc.id);
          },
        }
      }
    >
      {confirmingDiscard && (
        <DiscardConfirm
          pending={discard.isPending}
          onCancel={() => setConfirmingDiscard(false)}
          onConfirm={() => {
            if (discard.isPending) return;
            discard.mutate(doc.id, {
              onSuccess: () => {
                setConfirmingDiscard(false);
                onDiscarded?.();
              },
            });
          }}
        />
      )}
      {failure && (
        <p role="alert" className="text-[13px] text-danger-fg">
          {failure}
        </p>
      )}
      {data && (
        <ApproveSteps
          detail={data}
          bridge={bridge}
          canManagePeriods={can(role, "periods:manage")}
          onRetry={approve}
        />
      )}
    </DetailView>
  );
}

export interface DetailActions {
  plan: ActionPlan;
  /** a request is in flight: every action waits */
  busy: boolean;
  onApprove: () => void;
  onDiscard: () => void;
  onRequeue: () => void;
}

export interface EditFocus {
  invoice: number;
  field: EditField;
}

export function DetailView({
  doc,
  detail,
  failed,
  onRetry,
  onEdit,
  actions,
  companyGstin,
  companyId = null,
  children,
}: {
  doc: DocumentRow;
  detail: DocumentDetail | undefined;
  failed: boolean;
  onRetry: () => void;
  /** set only when the reading can be corrected */
  onEdit?: (focus?: EditFocus) => void;
  /** Approve & post / Discard / Re-queue, as the document allows */
  actions?: DetailActions;
  companyGstin?: string;
  /** for the "View original" modal */
  companyId?: string | null;
  /** shown under the header: confirmations, the post step, errors */
  children?: React.ReactNode;
}) {
  const plan = actions?.plan;
  const busy = actions?.busy ?? false;
  const [viewing, setViewing] = useState(false);
  const closeViewer = useCallback(() => setViewing(false), []);
  const hasOriginal = !!detail?.original && detail.original.state !== "none";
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
          <div className="flex flex-wrap items-center justify-end gap-2">
            {plan?.approve && (
              <button
                type="button"
                onClick={actions!.onApprove}
                disabled={busy || !!plan.approveDisabled}
                className={PRIMARY}
                title={
                  plan.approveDisabled ??
                  "Creates draft voucher(s) from this reading. You post them next."
                }
              >
                ✓ Approve &amp; post
              </button>
            )}
            {plan?.requeueHint && (
              <span className="text-[12px] text-muted" data-hint="stuck">
                {plan.requeueHint}
              </span>
            )}
            {plan?.requeue === "primary" && (
              <button
                type="button"
                onClick={actions!.onRequeue}
                disabled={busy}
                className={PRIMARY}
                title={
                  plan.requeueHint
                    ? `${plan.requeueHint}: read the stored file again`
                    : "Read the stored file again"
                }
              >
                ↻ Re-queue
              </button>
            )}
            {onEdit && (
              <button
                type="button"
                onClick={() => onEdit()}
                disabled={busy}
                className={GHOST}
              >
                {detail && isFixAndRecheck(detail)
                  ? "Fix & re-check"
                  : "✎ Edit OCR"}
              </button>
            )}
            {hasOriginal && (
              <button
                type="button"
                onClick={() => setViewing(true)}
                className={GHOST}
              >
                <FileSearch className="size-3.5" /> View original
              </button>
            )}
            {plan?.requeue === "secondary" && (
              <button
                type="button"
                onClick={actions!.onRequeue}
                disabled={busy}
                className={QUIET}
                title="Read the file again from scratch. Its current reading is cleared; a true duplicate is flagged again."
              >
                Re-run OCR
              </button>
            )}
            {plan?.discard && (
              <button
                type="button"
                onClick={actions!.onDiscard}
                disabled={busy}
                className={QUIET}
              >
                Discard
              </button>
            )}
            <DocumentPill doc={doc} />
          </div>
        </div>
        {plan?.approveBlocked && (
          <p className="mb-3 rounded-lg bg-info-bg px-3 py-2 text-[12.5px] text-info-fg">
            {plan.approveBlocked}
          </p>
        )}
        {plan?.approveDisabled && (
          <p
            data-note="approve-disabled"
            className="mb-3 text-[12.5px] text-muted"
          >
            {plan.approveDisabled}
          </p>
        )}
        {children && <div className="mb-3 space-y-2 empty:hidden">{children}</div>}
        {detail ? (
          <>
            {detail.invoices.length > 0 ? (
              <ExtractedFields
                invoices={detail.invoices}
                documentId={detail.id}
                readings={detail.extraction?.invoices}
                issueActions={{
                  onEditField:
                    onEdit &&
                    ((invoice, field) => onEdit({ invoice, field })),
                  onDiscard: plan?.discard ? actions!.onDiscard : undefined,
                  busy,
                  companyGstin,
                }}
              />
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
          <PartyMatchNote invoices={detail.invoices} />
          <LifecycleStepper stages={deriveLifecycle(detail)} />
        </>
      )}
      {/* a sibling of the panel and of any confirm dialog, never inside one */}
      {viewing && detail && (
        <OriginalModal
          companyId={companyId}
          docId={detail.id}
          filename={doc.filename}
          original={detail.original}
          onClose={closeViewer}
        />
      )}
    </div>
  );
}
