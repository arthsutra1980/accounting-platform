import { describe, expect, it } from "vitest";

import { ApiError } from "@/lib/api/errors";
import type { DocumentStatus } from "@/lib/api/auth-types";
import {
  actionFailure,
  draftsToPost,
  friendlyBridgeRefusal,
  GSTR2A_NOTE,
  planActions,
  STUCK_HINT,
} from "@/lib/inbox-actions";
import { documentDetail } from "@/test/fixtures/inbox";

const ALL = { bridge: true, write: true };

describe("planActions", () => {
  it.each<[DocumentStatus, boolean, boolean, string | null]>([
    ["uploaded", false, true, null],
    ["queued", false, true, null],
    ["processing", false, true, null],
    ["extracted", true, true, null],
    ["reviewed", true, true, null],
    ["partially_bridged", true, false, null],
    ["bridged", false, false, null],
    ["failed", false, true, "primary"],
    ["rejected_duplicate", false, true, "secondary"],
  ])("%s: approve %s, discard %s, re-queue %s", (status, approve, discard, requeue) => {
    expect(planActions(documentDetail({ status }), ALL)).toEqual({
      approve,
      approveBlocked: null,
      discard,
      requeue,
      requeueHint: null,
    });
  });

  it.each<DocumentStatus>(["queued", "processing"])(
    "re-queues a stuck %s document, with a hint",
    (status) => {
      expect(planActions(documentDetail({ status, stale: true }), ALL)).toMatchObject({
        requeue: "primary",
        requeueHint: STUCK_HINT,
      });
      expect(
        planActions(documentDetail({ status, stale: true }), { bridge: true, write: false })
      ).toMatchObject({ requeue: null, requeueHint: null });
    }
  );

  it("ignores stale outside queued/processing", () => {
    expect(
      planActions(documentDetail({ status: "extracted", stale: true }), ALL)
    ).toMatchObject({ requeue: null, requeueHint: null });
  });

  it("never approves a GSTR-2A, and explains", () => {
    const plan = planActions(documentDetail({ kind: "gstr2a" }), ALL);
    expect(plan.approve).toBe(false);
    expect(plan.approveBlocked).toBe(GSTR2A_NOTE);
  });

  it("offers nothing on a discarded document", () => {
    expect(
      planActions(documentDetail({ status: "failed", discarded_at: "2026-11-30" }), ALL)
    ).toEqual({
      approve: false,
      approveBlocked: null,
      discard: false,
      requeue: null,
      requeueHint: null,
    });
  });

  it("needs an invoice to approve", () => {
    expect(planActions(documentDetail({ invoices: [] }), ALL).approve).toBe(false);
  });

  it("follows the role's rights", () => {
    const maker = planActions(documentDetail(), { bridge: true, write: false });
    expect(maker).toMatchObject({ approve: true, discard: false });
    const viewer = planActions(documentDetail({ status: "failed" }), {
      bridge: false,
      write: false,
    });
    expect(viewer).toMatchObject({ approve: false, discard: false, requeue: null });
  });
});

describe("friendlyBridgeRefusal", () => {
  it.each([
    ["a 'gstr2a' document is never bridged into vouchers", GSTR2A_NOTE],
    ["GSTR-2A rows are reconciliation input and are never bridged", GSTR2A_NOTE],
    ["a discarded document cannot be bridged", "This document was discarded, so it can't be posted."],
    ["a 'queued' document cannot be bridged", "This document hasn't been read and reviewed yet"],
    ["a 'bridged' document cannot be bridged", "while it is “Bridged”"],
    ["this document failed extraction; there is nothing to bridge", "Re-queue it first"],
    ["no invoice in this document can be bridged", "No invoice in this file can be posted"],
    ["some other reason", "some other reason"],
  ])("%s", (raw, expected) => {
    expect(friendlyBridgeRefusal(raw)).toContain(expected);
  });
});

describe("actionFailure", () => {
  it("reads a string 409 detail", () => {
    const err = new ApiError("x", 409, "a 'bridged' document cannot be discarded");
    expect(actionFailure(err, "discard")).toBe(
      "It is “Bridged” now, so it can't be discarded. The inbox has been refreshed."
    );
  });

  it("reads a coded object 409 detail", () => {
    const err = new ApiError("x", 409, { code: "stale", message: "a discarded document cannot be re-queued" });
    expect(actionFailure(err, "requeue")).toBe("A discarded document can't be re-queued.");
  });

  it("turns a still_processing 409 into a wait, in whole minutes rounded up", () => {
    const busy = (retry_after_seconds: unknown) =>
      new ApiError("x", 409, {
        code: "still_processing",
        message: "This document is still being read.",
        retry_after_seconds,
      });
    expect(actionFailure(busy(61), "requeue")).toContain("Try again in 2 min");
    expect(actionFailure(busy(1), "requeue")).toContain("Try again in 1 min");
    expect(actionFailure(busy(1800), "requeue")).toContain("Try again in 30 min");
    expect(actionFailure(busy(undefined), "requeue")).toContain("Try again later");
  });

  it("explains a missing original and a 404", () => {
    expect(
      actionFailure(
        new ApiError("x", 409, "this document has no stored original to read; upload it again"),
        "requeue"
      )
    ).toContain("Upload it again");
    expect(actionFailure(new ApiError("gone", 404), "discard")).toContain("no longer exists");
    expect(actionFailure(new Error("boom"), "discard")).toBe(
      "Something went wrong. Please try again."
    );
  });
});

describe("draftsToPost", () => {
  const voucher = (id: string, status: string, key: number | null, number: string | null = null) => ({
    id,
    status,
    number,
    source_item_key: key,
    voucher_type_id: "t",
    reversal_voucher_id: null,
  });

  it("lists one draft per invoice of a multi-invoice file", () => {
    const drafts = draftsToPost(
      { vouchers: [] },
      [
        { invoice_index: 0, status: "created", voucher_id: "a", voucher_status: "draft", error_code: null, message: null },
        { invoice_index: 1, status: "created", voucher_id: "b", voucher_status: "draft", error_code: null, message: null },
        { invoice_index: 2, status: "error", voucher_id: null, voucher_status: null, error_code: "NO_FY", message: "x" },
      ]
    );
    expect(drafts.map((d) => [d.id, d.label])).toEqual([
      ["a", "Invoice 1"],
      ["b", "Invoice 2"],
    ]);
  });

  it("lets the detail's voucher status win once it lists the voucher", () => {
    const drafts = draftsToPost(
      { vouchers: [voucher("a", "posted", 0, "PUR-1"), voucher("b", "draft", 1)] },
      [{ invoice_index: 0, status: "created", voucher_id: "a", voucher_status: "draft", error_code: null, message: null }]
    );
    expect(drafts.map((d) => [d.id, d.label])).toEqual([["b", "Invoice 2"]]);
  });
});
