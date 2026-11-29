/**
 * Document → draft voucher(s), and draft → posted, with the engine's own reasons
 * for refusing. Plain functions so they can be tested without a renderer.
 */
import * as api from "@/lib/api";
import { ApiError } from "@/lib/api/errors";
import type { BridgeItem, Voucher } from "@/lib/api/types";
import { toReviewedInvoice } from "@/lib/books";
import { useBatch, type BatchItem } from "@/lib/store/batch";

export type BridgeOutcome =
  | { kind: "result"; items: BridgeItem[] }
  | { kind: "refused"; message: string; items: BridgeItem[] };

/**
 * Save this session's edits to a document before it is booked, so the reviewed
 * reading — not the raw OCR — becomes the voucher (P4). Does nothing when
 * nothing was edited. Returns whether a review was saved.
 */
export async function saveSessionReview(
  documentId: string,
  sessionItems: BatchItem[]
): Promise<boolean> {
  const edited = sessionItems.filter(
    (i) => i.documentId === documentId && i.edited && i.docIndex !== undefined
  );
  if (edited.length === 0) return false;
  const stored = (await api.getDocument(documentId)).extraction?.invoices ?? [];
  // one entry per stored invoice, in order; {} leaves that invoice as stored
  const reviewed = stored.map((_, index) => {
    const item = edited.find((i) => i.docIndex === index);
    return item ? toReviewedInvoice(item.invoice) : {};
  });
  await api.putExtraction(documentId, reviewed);
  // so a later click can't overwrite a newer review with this session's copy
  useBatch.getState().markSaved(edited);
  return true;
}

/** A route's 409/422 `detail` is a domain message; surface it when it is text. */
function reasonFrom(err: ApiError): string {
  return typeof err.detail === "string" ? err.detail : err.message;
}

export async function bridgeWithReview(
  documentId: string
): Promise<BridgeOutcome> {
  try {
    // if saving the review fails we stop: never book the unreviewed reading
    await saveSessionReview(documentId, useBatch.getState().items);
    return { kind: "result", items: await api.bridgeDocument(documentId) };
  } catch (err) {
    if (!(err instanceof ApiError) || ![409, 413, 422].includes(err.status))
      throw err;
    // "nothing to bridge" carries {message, items}; other refusals are text.
    // A pydantic validation list is neither, and stays generic.
    const detail = err.detail as { message?: unknown; items?: unknown } | null;
    if (typeof detail?.message === "string" && Array.isArray(detail.items))
      return {
        kind: "refused",
        message: detail.message,
        items: detail.items as BridgeItem[],
      };
    return { kind: "refused", message: reasonFrom(err), items: [] };
  }
}

/** Post a draft; a refusal (locked period, unbalanced…) says why. */
export async function postWithReason(voucherId: string): Promise<Voucher> {
  try {
    return await api.postVoucher(voucherId);
  } catch (err) {
    if (err instanceof ApiError && (err.status === 409 || err.status === 422))
      throw new ApiError(
        `Couldn't post this voucher: ${reasonFrom(err)}`,
        err.status,
        err.detail
      );
    throw err;
  }
}
