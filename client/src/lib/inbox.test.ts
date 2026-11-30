import { QueryClient, QueryObserver } from "@tanstack/react-query";
import { afterEach, describe, expect, it, vi } from "vitest";

import * as auth from "@/lib/api/auth";
import type { DocumentRow, DocumentStatus } from "@/lib/api/auth-types";
import {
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

describe("status → pane", () => {
  it.each<DocumentStatus>([
    "uploaded",
    "queued",
    "processing",
    "extracted",
    "reviewed",
    "failed",
    "rejected_duplicate",
  ])("%s is pending", (status) => {
    expect(statusMeta(status).pane).toBe("pending");
  });

  it.each<DocumentStatus>(["bridged", "partially_bridged"])(
    "%s is processed",
    (status) => {
      expect(statusMeta(status).pane).toBe("processed");
    }
  );

  it("keeps an unknown status in view under pending", () => {
    expect(statusMeta("on_hold")).toMatchObject({
      pane: "pending",
      label: "on hold",
    });
    expect(statusMeta("constructor").pane).toBe("pending");
  });

  it("splits a list, keeping the server's order", () => {
    const { pending, processed } = splitByPane([
      doc("bridged"),
      doc("queued"),
      doc("partially_bridged"),
      doc("failed"),
    ]);
    expect(pending.map((d) => d.id)).toEqual(["queued", "failed"]);
    expect(processed.map((d) => d.id)).toEqual([
      "bridged",
      "partially_bridged",
    ]);
  });
});

describe("selection", () => {
  const docs = [doc("bridged"), doc("extracted")];

  it("defaults to the first pending row, then the first processed one", () => {
    expect(selectedDocument(docs, null)?.id).toBe("extracted");
    expect(selectedDocument([doc("bridged")], null)?.id).toBe("bridged");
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
