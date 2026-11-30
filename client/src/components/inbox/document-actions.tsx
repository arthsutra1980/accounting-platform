"use client";

import Link from "next/link";
import { Loader2 } from "lucide-react";

import { CreateYear } from "@/components/books/bridge-action";
import { BridgeResults } from "@/components/books/bridge-results";
import { PostVoucher } from "@/components/books/post-voucher";
import { Button } from "@/components/ui/button";
import type { BridgeOutcome } from "@/lib/bridge";
import type { DocumentDetail } from "@/lib/api/types";
import { draftsToPost, friendlyBridgeRefusal } from "@/lib/inbox-actions";
import { cn } from "@/lib/utils";

const NOTE =
  "rounded-[var(--radius)] border border-border bg-surface-2 px-3.5 py-3 text-[13px]";

function StepChip({
  n,
  label,
  done,
}: {
  n: number;
  label: string;
  done: boolean;
}) {
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 text-[11.5px] font-semibold",
        done ? "bg-success-bg text-success-fg" : "bg-surface-muted text-muted"
      )}
    >
      <span aria-hidden>{done ? "✓" : n}</span> {label}
    </span>
  );
}

/**
 * Approve & post, step two of two (P4: never a one-click post). Step one, the
 * header's Approve & post, only bridges the reading into DRAFT voucher(s);
 * here each draft — one per invoice in the file — is posted behind 0006's
 * PostVoucher confirmation. Also shown for a document reopened with drafts.
 */
export function ApproveSteps({
  detail,
  bridge,
  canManagePeriods,
  onRetry,
}: {
  detail: DocumentDetail;
  bridge: {
    isPending: boolean;
    error: Error | null;
    data: BridgeOutcome | undefined;
  };
  canManagePeriods: boolean;
  onRetry: () => void;
}) {
  const outcome = bridge.data;
  const drafts = draftsToPost(detail, outcome?.items);
  const live = detail.vouchers.filter((v) => v.status !== "cancelled");
  const posted = live.filter(
    (v) => v.status === "posted" && !v.reversal_voucher_id
  );
  const errors = outcome?.items.filter((i) => i.status === "error") ?? [];
  if (!bridge.isPending && !bridge.error && !outcome && drafts.length === 0)
    return null;

  return (
    <div className={cn(NOTE, "space-y-2.5")} aria-live="polite">
      <div className="flex flex-wrap items-center gap-2">
        <b className="font-semibold">Approve &amp; post</b>
        <StepChip n={1} label="Draft" done={live.length > 0 || drafts.length > 0} />
        <StepChip
          n={2}
          label="Post"
          done={drafts.length === 0 && posted.length > 0}
        />
      </div>

      {bridge.isPending && (
        <p className="flex items-center gap-2 text-muted">
          <Loader2 className="size-4 animate-spin" aria-hidden /> Creating
          draft vouchers…
        </p>
      )}
      {bridge.error && (
        <p role="alert" className="text-danger-fg">
          {bridge.error.message}
        </p>
      )}
      {outcome?.kind === "refused" && (
        <p role="alert" className="font-medium text-danger-fg">
          Not posted: {friendlyBridgeRefusal(outcome.message)}
        </p>
      )}
      {errors.length > 0 && (
        <BridgeResults
          items={errors}
          errorAction={(item) =>
            item.error_code === "NO_FY" && canManagePeriods ? (
              <CreateYear item={item} onCreated={onRetry} />
            ) : null
          }
        />
      )}

      {drafts.length > 1 && (
        <p className="text-muted">
          This file holds {drafts.length} invoices, so it made{" "}
          {drafts.length} draft vouchers. Check and post each one.
        </p>
      )}
      {drafts.map((d) => (
        <div key={d.id} className="space-y-1.5" data-draft={d.id}>
          <p className="flex flex-wrap items-center gap-2">
            <span className="font-medium">{d.label}</span>
            <span className="rounded-full bg-warning-bg px-2.5 py-0.5 text-xs font-medium text-warning-fg">
              Draft
            </span>
            <Link
              href={`/books/vouchers/${d.id}`}
              className="font-medium text-brand hover:underline"
            >
              Review draft →
            </Link>
          </p>
          <PostVoucher voucher={{ id: d.id, status: "draft" }} />
        </div>
      ))}

      {drafts.length === 0 && posted.length > 0 && !bridge.isPending && (
        <p className="text-success-fg">
          Posted {posted.map((v) => v.number ?? "voucher").join(", ")}. The
          document is now under Processed.
        </p>
      )}
    </div>
  );
}

/** The inline Discard confirmation (soft: the file is kept for audit). */
export function DiscardConfirm({
  pending,
  onConfirm,
  onCancel,
}: {
  pending: boolean;
  onConfirm: () => void;
  onCancel: () => void;
}) {
  return (
    <div
      role="alertdialog"
      aria-label="Discard this document?"
      className="flex flex-wrap items-center justify-between gap-3 rounded-[var(--radius)] border border-border bg-danger-bg/50 px-3.5 py-3"
    >
      <p className="max-w-[52ch] text-[13px] text-fg">
        Discard this document? It leaves the inbox and nothing is booked. The
        file is kept for the audit trail.
      </p>
      <div className="flex items-center gap-2">
        <Button variant="outline" size="sm" disabled={pending} onClick={onCancel}>
          Keep it
        </Button>
        <Button variant="danger" size="sm" disabled={pending} onClick={onConfirm}>
          {pending && <Loader2 className="size-4 animate-spin" />}
          Discard document
        </Button>
      </div>
    </div>
  );
}
