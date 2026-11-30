import { QueryClient, QueryObserver } from "@tanstack/react-query";
import { afterEach, describe, expect, it, vi } from "vitest";

import * as auth from "@/lib/api/auth";
import type {
  DocumentRow,
  DocumentStatus,
  DocumentVoucher,
} from "@/lib/api/auth-types";
import {
  inboxBadgeCount,
  inboxPane,
  inboxPollInterval,
  POLL_AFTER_ERROR_MS,
  POLL_MS,
  selectedDocument,
  splitByPane,
  statusMeta,
} from "@/lib/inbox";
import { inboxQueryOptions } from "@/lib/inbox-queries";

const doc = (status: DocumentStatus, id: string = status): DocumentRow => ({
  id,
  filename: `${id}.pdf`,
  kind: "invoice",
  status,
  created_at: null,
  confidence: null,
  vouchers: [],
  invoice_count: 0,
  party_name: null,
  invoice_number: null,
  total: null,
  party_is_new: null,
  stale: false,
});

const v = (status: string): DocumentVoucher => ({
  id: `v-${status}`,
  status,
  number: null,
  source_item_key: 0,
  voucher_type_id: "t",
  reversal_voucher_id: null,
});
const booked = (
  status: "bridged" | "partially_bridged",
  vouchers: DocumentVoucher[],
  id: string = status
): DocumentRow => ({ ...doc(status, id), vouchers });

describe("pane (UX.2: one rule for the panes and the badge)", () => {
  it.each<DocumentStatus>([
    "uploaded",
    "queued",
    "processing",
    "extracted",
    "reviewed",
    "failed",
  ])("%s is pending", (status) => {
    expect(inboxPane(doc(status))).toBe("pending");
  });

  it("keeps a document with an unposted draft voucher pending", () => {
    expect(inboxPane(booked("bridged", [v("draft")]))).toBe("pending");
    expect(inboxPane(booked("bridged", [v("posted"), v("draft")]))).toBe(
      "pending"
    );
  });

  it("keeps a Needs review document pending", () => {
    // invoices left unbooked
    expect(inboxPane(booked("partially_bridged", [v("posted")]))).toBe(
      "pending"
    );
    // its voucher cancelled
    expect(inboxPane(booked("bridged", [v("cancelled")]))).toBe("pending");
  });

  it("files Posted and Rejected · Duplicate under processed", () => {
    expect(inboxPane(booked("bridged", [v("posted")]))).toBe("processed");
    expect(inboxPane(doc("rejected_duplicate"))).toBe("processed");
  });

  it("keeps an unknown status in view under pending", () => {
    expect(statusMeta("on_hold").label).toBe("on hold");
    expect(inboxPane(doc("on_hold" as DocumentStatus))).toBe("pending");
    expect(inboxPane(doc("constructor" as DocumentStatus))).toBe("pending");
  });

  it("splits a list, keeping the server's order", () => {
    const { pending, processed } = splitByPane([
      booked("bridged", [v("posted")], "posted"),
      doc("queued"),
      booked("bridged", [v("draft")], "draft"),
      doc("rejected_duplicate"),
      doc("failed"),
      booked("partially_bridged", [v("posted")], "needs-review"),
    ]);
    expect(pending.map((d) => d.id)).toEqual([
      "queued",
      "draft",
      "failed",
      "needs-review",
    ]);
    expect(processed.map((d) => d.id)).toEqual(["posted", "rejected_duplicate"]);
  });

  it("badge = the Pending pane's count", () => {
    const docs = [
      booked("bridged", [v("posted")], "posted"),
      booked("bridged", [v("draft")], "draft"),
      booked("partially_bridged", [v("posted")], "needs-review"),
      doc("rejected_duplicate"),
      doc("extracted"),
      doc("processing"),
    ];
    expect(inboxBadgeCount(docs)).toBe(splitByPane(docs).pending.length);
    expect(inboxBadgeCount(docs)).toBe(4);
  });
});

describe("selection", () => {
  const docs = [booked("bridged", [v("posted")]), doc("extracted")];

  it("defaults to the first pending row, then the first processed one", () => {
    expect(selectedDocument(docs, null)?.id).toBe("extracted");
    expect(selectedDocument([docs[0]], null)?.id).toBe("bridged");
    expect(selectedDocument([], null)).toBeNull();
  });

  it("keeps the chosen row, and falls back once it is gone", () => {
    expect(selectedDocument(docs, "bridged")?.id).toBe("bridged");
    expect(selectedDocument(docs, "discarded")?.id).toBe("extracted");
  });
});

describe("polling", () => {
  it.each<DocumentStatus>(["queued", "processing"])(
    "polls while a document is %s",
    (status) => {
      expect(inboxPollInterval([doc("bridged"), doc(status)])).toBe(POLL_MS);
    }
  );

  it("backs off while the list can't be fetched", () => {
    expect(inboxPollInterval([doc("queued")], true)).toBe(POLL_AFTER_ERROR_MS);
  });

  it("does not poll when nothing is in flight", () => {
    const settled = (
      [
        "uploaded",
        "extracted",
        "reviewed",
        "failed",
        "rejected_duplicate",
        "partially_bridged",
        "bridged",
      ] as const
    ).map((s) => doc(s));
    expect(inboxPollInterval(settled)).toBe(false);
    expect(inboxPollInterval([])).toBe(false);
    expect(inboxPollInterval(undefined)).toBe(false);
  });

  afterEach(() => {
    vi.useRealTimers();
    vi.restoreAllMocks();
  });

  it("advances queued → processing → extracted, then stops fetching", async () => {
    vi.useFakeTimers();
    // React Query only runs intervals when it believes it is in a browser (jsdom)
    const replies: DocumentStatus[] = ["queued", "processing", "extracted"];
    const list = vi
      .spyOn(auth, "listDocuments")
      .mockImplementation(async () => [doc(replies.shift()!, "d1")]);
    const client = new QueryClient();
    const observer = new QueryObserver(client, inboxQueryOptions("c1"));
    const status = () => observer.getCurrentResult().data?.[0].status;
    const unsubscribe = observer.subscribe(() => {});

    await vi.advanceTimersByTimeAsync(0);
    expect(status()).toBe("queued");
    await vi.advanceTimersByTimeAsync(POLL_MS);
    expect(status()).toBe("processing");
    await vi.advanceTimersByTimeAsync(POLL_MS);
    expect(status()).toBe("extracted");

    await vi.advanceTimersByTimeAsync(POLL_MS * 10);
    expect(list).toHaveBeenCalledTimes(3);
    unsubscribe();
    client.clear();
  });
});
