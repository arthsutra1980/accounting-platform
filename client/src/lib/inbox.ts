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
