import { describe, expect, it } from "vitest";

import type { DocumentRow, DocumentVoucher } from "@/lib/api/auth-types";
import {
  confidencePercent,
  documentPill,
  inboxBadgeCount,
  needsMastersCheck,
  rowIndicators,
} from "@/lib/inbox";

const v = (status: string, over: Partial<DocumentVoucher> = {}): DocumentVoucher => ({
  id: `v-${status}-${Math.random()}`,
  status,
  number: status === "posted" ? "PUR-0001" : null,
  source_item_key: 0,
  voucher_type_id: "t",
  reversal_voucher_id: null,
  ...over,
});

const row = (
  status: string,
  vouchers: DocumentVoucher[] = [],
  over: Partial<DocumentRow> = {}
): DocumentRow =>
  ({
    id: `${status}-${vouchers.length}`,
    filename: "f.pdf",
    kind: "invoice",
    status,
    created_at: null,
    confidence: null,
    vouchers,
    invoice_count: 1,
    party_name: null,
    invoice_number: null,
    total: null,
    party_is_new: null,
    stale: false,
    ...over,
  }) as DocumentRow;

describe("documentPill", () => {
  it.each([
    ["uploaded", [], "Uploaded", "neutral"],
    ["queued", [], "Queued", "info"],
    ["processing", [], "Processing", "info"],
    ["extracted", [], "Review", "warn"],
    ["reviewed", [], "Review", "warn"],
    ["failed", [], "Failed", "bad"],
    ["rejected_duplicate", [], "Rejected · Duplicate", "bad"],
    ["bridged", [v("draft")], "Draft", "warn"],
    ["bridged", [v("posted"), v("draft")], "Draft", "warn"],
    ["partially_bridged", [v("draft")], "Draft", "warn"],
    ["partially_bridged", [v("posted")], "Needs review", "warn"],
    ["bridged", [v("posted")], "Posted", "good"],
    ["bridged", [v("posted"), v("posted")], "Posted", "good"],
    ["bridged", [v("posted", { reversal_voucher_id: "r" })], "Needs review", "warn"],
    ["bridged", [v("posted"), v("cancelled")], "Needs review", "warn"],
    ["bridged", [v("cancelled")], "Needs review", "warn"],
    ["bridged", [], "Needs review", "warn"],
  ] as const)("%s with %j → %s", (status, vouchers, label, tone) => {
    expect(documentPill(row(status, [...vouchers]))).toMatchObject({ label, tone });
  });

  it("spins only while the job owns the document", () => {
    expect(documentPill(row("queued")).inFlight).toBe(true);
    expect(documentPill(row("processing")).inFlight).toBe(true);
    expect(documentPill(row("extracted")).inFlight).toBeUndefined();
  });

  it("names an unknown status as it is", () => {
    expect(documentPill(row("on_hold")).label).toBe("on hold");
  });
});

describe("inboxBadgeCount", () => {
  it("counts pending, processing and draft documents, not posted or duplicates", () => {
    const docs = [
      row("queued"),
      row("processing"),
      row("extracted"),
      row("reviewed"),
      row("failed"),
      row("bridged", [v("draft"), v("draft")]), // one document, two drafts → 1
      row("partially_bridged", [v("posted")]), // needs review
      row("bridged", [v("posted")]), // posted: done
      row("rejected_duplicate"), // rejected: done
    ];
    expect(inboxBadgeCount(docs)).toBe(7);
  });

  it("is 0 without data", () => {
    expect(inboxBadgeCount(undefined)).toBe(0);
    expect(inboxBadgeCount([])).toBe(0);
  });
});

describe("confidencePercent", () => {
  it("reads fractions and percentages; null stays null", () => {
    expect(confidencePercent(null)).toBeNull();
    expect(confidencePercent(0.934)).toBe(93);
    expect(confidencePercent(88)).toBe(88);
    expect(confidencePercent(140)).toBe(100);
    expect(confidencePercent(Number.NaN)).toBeNull();
  });
});

describe("row indicators", () => {
  const read = (party_is_new: boolean | null, over: Partial<DocumentRow> = {}) =>
    row("extracted", [], { party_is_new, ...over });

  it("follows the list's party_is_new; null shows nothing", () => {
    expect(rowIndicators(read(true)).party).toBe("new");
    expect(rowIndicators(read(false)).party).toBe("known");
    expect(rowIndicators(read(null)).party).toBeNull();
  });

  it("marks a new item only from has_new_item === true (D-003)", () => {
    expect(rowIndicators(read(false))).toEqual({ party: "known", item: null });
    expect(rowIndicators(read(true, { invoice_count: 3 }))).toEqual({
      party: "new",
      item: null,
    });
    expect(rowIndicators(read(false, { has_new_item: true })).item).toBe("new");
    expect(rowIndicators(read(false, { has_new_item: false })).item).toBeNull();
    expect(rowIndicators(read(false, { has_new_item: null })).item).toBeNull();
    // independent of the party flag
    expect(rowIndicators(read(null, { has_new_item: true }))).toEqual({
      party: null,
      item: "new",
    });
  });

  it("shows nothing once booked or for other kinds", () => {
    expect(
      rowIndicators(row("bridged", [], { party_is_new: true, has_new_item: true }))
    ).toEqual({ party: null, item: null });
    expect(
      rowIndicators(read(true, { kind: "gstr2a", has_new_item: true }))
    ).toEqual({ party: null, item: null });
    expect(rowIndicators(read(true, { kind: "gstr2a" })).party).toBeNull();
  });

  it("checks masters only for read, unbooked invoices", () => {
    expect(needsMastersCheck(row("extracted"))).toBe(true);
    expect(needsMastersCheck(row("reviewed"))).toBe(true);
    expect(needsMastersCheck(row("bridged"))).toBe(false);
    expect(needsMastersCheck(row("extracted", [], { kind: "gstr2a" }))).toBe(false);
  });
});
