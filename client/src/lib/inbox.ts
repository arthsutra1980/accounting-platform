/**
 * Document inbox logic (plan 0008): which pane a document sits in, what its
 * status is called, and whether the list still needs polling.
 */
import type { DocumentRow, DocumentStatus } from "@/lib/api/auth-types";

export type InboxPane = "pending" | "processed";

type Tone = "neutral" | "info" | "warn" | "good" | "bad";

interface StatusMeta {
  pane: InboxPane;
  label: string;
  tone: Tone;
  /** the extraction job still owns it, so it will change on its own */
  inFlight?: boolean;
}

export const STATUS_META: Record<DocumentStatus, StatusMeta> = {
  // the column default on older rows; no job is working on it
  uploaded: { pane: "pending", label: "Uploaded", tone: "neutral" },
  queued: { pane: "pending", label: "Queued", tone: "info", inFlight: true },
  processing: {
    pane: "pending",
    label: "Processing",
    tone: "info",
    inFlight: true,
  },
  extracted: { pane: "pending", label: "Extracted", tone: "warn" },
  reviewed: { pane: "pending", label: "Reviewed", tone: "warn" },
  failed: { pane: "pending", label: "Failed", tone: "bad" },
  rejected_duplicate: { pane: "pending", label: "Duplicate", tone: "bad" },
  partially_bridged: {
    pane: "processed",
    label: "Partly bridged",
    tone: "warn",
  },
  bridged: { pane: "processed", label: "Bridged", tone: "good" },
};

/** A status this build doesn't know stays in view under Pending. */
export function statusMeta(status: string): StatusMeta {
  return Object.hasOwn(STATUS_META, status)
    ? STATUS_META[status as DocumentStatus]
    : { pane: "pending", label: status.replace(/_/g, " "), tone: "neutral" };
}

export function splitByPane(docs: DocumentRow[]) {
  const panes: Record<InboxPane, DocumentRow[]> = {
    pending: [],
    processed: [],
  };
  for (const d of docs) panes[statusMeta(d.status).pane].push(d);
  return panes;
}

/** The chosen document while it is listed, else the first one on screen. */
export function selectedDocument(
  docs: DocumentRow[],
  selectedId: string | null
): DocumentRow | null {
  const { pending, processed } = splitByPane(docs);
  return (
    docs.find((d) => d.id === selectedId) ?? pending[0] ?? processed[0] ?? null
  );
}

export const isInFlight = (status: string) => !!statusMeta(status).inFlight;

export const POLL_MS = 2_000;
/** while the list can't be fetched: slower, so errors don't pile up */
export const POLL_AFTER_ERROR_MS = 10_000;

/** React Query `refetchInterval`: poll only while something is in flight. */
export function inboxPollInterval(
  docs: DocumentRow[] | undefined,
  failing = false
): number | false {
  if (!docs?.some((d) => isInFlight(d.status))) return false;
  return failing ? POLL_AFTER_ERROR_MS : POLL_MS;
}

// ——— row pills, confidence, nav badge (plan 0008, FE4.2) ————————————————

export type PillKey =
  | "uploaded"
  | "queued"
  | "processing"
  | "review"
  | "failed"
  | "duplicate"
  | "draft"
  | "needs_review"
  | "posted";

export interface DocumentPill {
  key: PillKey;
  label: string;
  tone: Tone;
  inFlight?: boolean;
  /** a longer reason, for the pill's tooltip */
  hint?: string;
}

const PILLS: Record<PillKey, Omit<DocumentPill, "hint">> = {
  uploaded: { key: "uploaded", label: "Uploaded", tone: "neutral" },
  queued: { key: "queued", label: "Queued", tone: "info", inFlight: true },
  processing: {
    key: "processing",
    label: "Processing",
    tone: "info",
    inFlight: true,
  },
  review: { key: "review", label: "Review", tone: "warn" },
  failed: { key: "failed", label: "Failed", tone: "bad" },
  duplicate: { key: "duplicate", label: "Rejected · Duplicate", tone: "bad" },
  draft: { key: "draft", label: "Draft", tone: "warn" },
  needs_review: { key: "needs_review", label: "Needs review", tone: "warn" },
  posted: { key: "posted", label: "Posted", tone: "good" },
};

const pill = (key: PillKey, hint?: string): DocumentPill => ({
  ...PILLS[key],
  ...(hint ? { hint } : {}),
});

/**
 * The row's pill, from its status and its linked vouchers' statuses. Once a
 * document is bridged its own status says only that vouchers exist, so the
 * vouchers decide: any draft → Draft; all in effect → Posted; anything
 * cancelled, reversed or missing (or invoices left unbooked) → Needs review.
 */
export function documentPill(doc: {
  status: string;
  vouchers: DocumentRow["vouchers"];
}): DocumentPill {
  switch (doc.status) {
    case "uploaded":
      return pill("uploaded", "Stored, not queued for reading.");
    case "queued":
      return pill("queued", "Waiting to be read.");
    case "processing":
      return pill("processing", "Being read now.");
    case "extracted":
      return pill("review", "Read. Check the fields, then approve & post.");
    case "reviewed":
      return pill("review", "Corrections saved. Approve & post when ready.");
    case "failed":
      return pill("failed", "Couldn't be read. Re-queue it to try again.");
    case "rejected_duplicate":
      return pill("duplicate", "Already in the inbox. Fix & re-check if misread.");
    case "partially_bridged":
    case "bridged": {
      const live = doc.vouchers.filter((v) => v.status !== "cancelled");
      const drafts = live.filter((v) => v.status !== "posted");
      if (drafts.length > 0)
        return pill(
          "draft",
          `${drafts.length} draft voucher${drafts.length === 1 ? "" : "s"} waiting to be posted.`
        );
      if (doc.status === "partially_bridged")
        return pill("needs_review", "Some invoices have no voucher yet.");
      if (live.length === 0)
        return pill("needs_review", "No voucher in effect (cancelled or missing).");
      if (live.length < doc.vouchers.length || live.some((v) => v.reversal_voucher_id))
        return pill("needs_review", "A voucher was cancelled or reversed.");
      return pill("posted");
    }
    default:
      return {
        key: "uploaded",
        label: doc.status.replace(/_/g, " "),
        tone: "neutral",
      };
  }
}

/** Below this an OCR read is flagged for a careful check. */
export const LOW_CONFIDENCE = 80;

/**
 * `confidence` as a whole percent, or null when the reader gave none (always,
 * today). Accepts a 0–1 fraction or a 0–100 percentage.
 */
export function confidencePercent(confidence: number | null): number | null {
  if (confidence === null || !Number.isFinite(confidence)) return null;
  const pct = confidence <= 1 ? confidence * 100 : confidence;
  return Math.max(0, Math.min(100, Math.round(pct)));
}

/**
 * The Document inbox nav badge: every listed document that still needs
 * someone, or is still being read — pending (uploaded / extracted / reviewed /
 * failed), processing (queued / processing) and draft (bridged with a draft
 * voucher, or needing review). Only Posted and Rejected · Duplicate are left
 * out (as in the mockup). Counts documents, not vouchers.
 */
export function inboxBadgeCount(docs: DocumentRow[] | undefined): number {
  if (!docs) return 0;
  return docs.filter((d) => {
    const { key } = documentPill(d);
    return key !== "posted" && key !== "duplicate";
  }).length;
}

/** Rows whose masters note matters: read, not yet booked, an invoice. */
export const needsMastersCheck = (d: Pick<DocumentRow, "status" | "kind">) =>
  d.kind === "invoice" && (d.status === "extracted" || d.status === "reviewed");

/**
 * The row's new-party / new-item hints, from the list row alone (no detail
 * fetch). `party` follows the list's `party_is_new` (null → nothing), shown
 * only while the file can still be booked. Every read invoice counts as
 * bringing new items: there are no stock masters yet, and nothing is created
 * for them (stock is deferred) — informational.
 */
export function rowIndicators(
  d: Pick<DocumentRow, "status" | "kind" | "party_is_new" | "invoice_count">
): { party: "new" | "known" | null; newItem: boolean } {
  if (!needsMastersCheck(d)) return { party: null, newItem: false };
  const party =
    d.party_is_new === true ? "new" : d.party_is_new === false ? "known" : null;
  return { party, newItem: d.invoice_count > 0 };
}
