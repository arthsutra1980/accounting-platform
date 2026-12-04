/**
 * Detail actions of the Document inbox (plan 0008, FE4.1): which of Approve &
 * post / Discard / Re-queue a document offers, and the engine's refusals in
 * words a user can act on. Pure functions, tested without a renderer.
 */
import { ApiError } from "@/lib/api/errors";
import type { BridgeItem, DocumentDetail, Invoice } from "@/lib/api/types";
import { statusMeta } from "@/lib/inbox";

/** What the signed-in role may do (a UI mirror; the server decides). */
export interface ActionRights {
  /** vouchers:write — bridge into drafts */
  bridge: boolean;
  /** documents:write — discard, re-queue */
  write: boolean;
}

export interface ActionPlan {
  approve: boolean;
  /** why an otherwise readable document is never posted (GSTR-2A…) */
  approveBlocked: string | null;
  /** Approve & post is shown but refused: every invoice has an error */
  approveDisabled?: string;
  discard: boolean;
  /**
   * failed, or queued/processing stuck past 30 min → primary; rejected
   * duplicate → secondary (Fix & re-check leads)
   */
  requeue: "primary" | "secondary" | null;
  /** why re-queue is offered on a document that is still "being read" */
  requeueHint: string | null;
}

export const STUCK_HINT = "Stuck for over 30 min";

export const ERRORS_BLOCK_NOTE =
  "Approve & post is blocked until the errors below are resolved.";

/** The server won't bridge an invoice holding an error (`_require_bridgeable`). */
const hasError = (invoice: Invoice) =>
  (invoice.exceptions ?? []).some((e) => e.severity === "error");

export const GSTR2A_NOTE =
  "GSTR-2A files are reconciliation input: they are matched against your purchases and never posted.";

/** Statuses the bridge accepts (document_status.sources_of(BRIDGED)). */
const BRIDGEABLE = new Set(["extracted", "reviewed", "partially_bridged"]);
/** A job in these may be re-queued once the server flags it stale. */
const IN_EXTRACTION = new Set(["queued", "processing"]);
/** The server refuses to discard these: their vouchers need the evidence. */
const UNDISCARDABLE = new Set(["partially_bridged", "bridged"]);

export function planActions(
  detail: DocumentDetail,
  rights: ActionRights
): ActionPlan {
  const live = detail.discarded_at === null;
  const stuck = IN_EXTRACTION.has(detail.status) && detail.stale === true;
  const isInvoice = detail.kind === "invoice";
  const approveBlocked =
    detail.kind === "gstr2a"
      ? GSTR2A_NOTE
      : !isInvoice
        ? "Only invoices are posted from the inbox."
        : null;
  const approve =
    live &&
    rights.bridge &&
    isInvoice &&
    BRIDGEABLE.has(detail.status) &&
    detail.invoices.length > 0;
  const readings = detail.extraction?.invoices ?? [];
  // the bridge works per invoice, so one clean invoice keeps the file approvable
  const allErrored = readings.length > 0 && readings.every(hasError);
  return {
    approve,
    ...(approve && allErrored ? { approveDisabled: ERRORS_BLOCK_NOTE } : {}),
    approveBlocked: live ? approveBlocked : null,
    discard: live && rights.write && !UNDISCARDABLE.has(detail.status),
    requeue:
      !live || !rights.write
        ? null
        : detail.status === "failed" || stuck
          ? "primary"
          : detail.status === "rejected_duplicate"
            ? "secondary"
            : null,
    requeueHint: live && rights.write && stuck ? STUCK_HINT : null,
  };
}

/**
 * The bridge's refusal text, rewritten for the inbox. The engine's messages are
 * curated but written for developers ("a 'queued' document cannot be bridged").
 */
export function friendlyBridgeRefusal(message: string): string {
  if (/gstr-?2a|never bridged/i.test(message)) return GSTR2A_NOTE;
  if (/a discarded document/i.test(message))
    return "This document was discarded, so it can't be posted.";
  if (/failed extraction/i.test(message))
    return "This file couldn't be read, so there is nothing to post. Re-queue it first.";
  if (/holds no invoices|no invoice in this document/i.test(message))
    return "No invoice in this file can be posted. Fix the OCR fields and try again.";
  const status = /'([a-z_]+)' document cannot be bridged/.exec(message)?.[1];
  if (status)
    return status === "queued" ||
      status === "processing" ||
      status === "uploaded"
      ? "This document hasn't been read and reviewed yet. Wait until it shows Review, then approve it."
      : `This document can't be posted while it is “${statusMeta(status).label}”. It may have changed — the inbox has been refreshed.`;
  return message;
}

/** A discard / re-queue failure, from its 404 / 409 (string or coded detail). */
export function actionFailure(
  err: unknown,
  action: "discard" | "requeue"
): string {
  if (!(err instanceof ApiError))
    return "Something went wrong. Please try again.";
  if (err.status === 404)
    return "This document no longer exists. The inbox has been refreshed.";
  if (err.status === 409) {
    const d = err.detail;
    const coded = d && typeof d === "object" ? (d as Record<string, unknown>) : null;
    if (coded?.code === "still_processing") {
      const secs = Number(coded.retry_after_seconds);
      const mins = Number.isFinite(secs) && secs > 0 ? Math.ceil(secs / 60) : null;
      return `This document is still being read. ${
        mins === null
          ? "Try again later"
          : `Try again in ${mins} min`
      } if it doesn't finish.`;
    }
    const text =
      typeof d === "string"
        ? d
        : d && typeof d === "object" && typeof (d as { message?: unknown }).message === "string"
          ? (d as { message: string }).message
          : err.message;
    if (/a discarded document/i.test(text))
      return action === "discard"
        ? "This document was already discarded."
        : "A discarded document can't be re-queued.";
    if (/no stored original/i.test(text))
      return "The original file isn't stored, so it can't be read again. Upload it again.";
    const status = /'([a-z_]+)' document cannot be/.exec(text)?.[1];
    if (status)
      return `It is “${statusMeta(status).label}” now, so it can't be ${
        action === "discard" ? "discarded" : "re-queued"
      }. The inbox has been refreshed.`;
    return text;
  }
  return err.message;
}

export interface DraftRef {
  id: string;
  status: string;
  /** voucher number, else which invoice of the file it came from */
  label: string;
}

const invoiceLabel = (index: number | null | undefined) =>
  index === null || index === undefined ? "Draft voucher" : `Invoice ${index + 1}`;

/**
 * The drafts still to post: the document's own draft vouchers, plus any the
 * bridge just made that the (refetching) detail doesn't list yet. Once the
 * detail lists a voucher its status wins, so a posted one drops out.
 */
export function draftsToPost(
  detail: Pick<DocumentDetail, "vouchers">,
  bridged: BridgeItem[] = []
): DraftRef[] {
  const known = new Set(detail.vouchers.map((v) => v.id));
  const fromDetail = detail.vouchers
    .filter((v) => v.status === "draft")
    .map((v) => ({
      id: v.id,
      status: v.status,
      label: v.number ?? invoiceLabel(v.source_item_key),
    }));
  const fresh = bridged
    .filter(
      (i) => i.voucher_id && i.voucher_status === "draft" && !known.has(i.voucher_id)
    )
    .map((i) => ({
      id: i.voucher_id!,
      status: "draft",
      label: invoiceLabel(i.invoice_index),
    }));
  return [...fromDetail, ...fresh];
}
