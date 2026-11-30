import { describe, expect, it } from "vitest";

import type { DocumentStatus, DocumentVoucher } from "@/lib/api/auth-types";
import type { DocumentDetail } from "@/lib/api/types";
import { deriveLifecycle, documentVersion, type StageId } from "@/lib/lifecycle";
import { documentDetail, documentInvoice } from "@/test/fixtures/inbox";

const voucher = (over: Partial<DocumentVoucher> = {}): DocumentVoucher => ({
  id: "v1",
  status: "draft",
  number: null,
  source_item_key: 0,
  voucher_type_id: "t",
  reversal_voucher_id: null,
  ...over,
});
const posted = voucher({ status: "posted", number: "PUR-0001" });

/** upload, classify, ocr, validate, masters, draft, post, review, reporting */
const states = (d: DocumentDetail) =>
  deriveLifecycle(d)
    .map((s) => s.state)
    .join(" ");
const stage = (d: DocumentDetail, id: StageId) =>
  deriveLifecycle(d).find((s) => s.id === id)!;
const exception = (severity: "error" | "warning" | "info", message: string) => ({
  invoices: [{ exceptions: [{ code: "X", severity, message }] }],
});
const reading = (e: ReturnType<typeof exception>) =>
  e as unknown as DocumentDetail["extraction"];

describe("deriveLifecycle: status → stage states", () => {
  it.each<[DocumentStatus, DocumentVoucher[], string]>([
    ["uploaded", [], "ok ok off off off off off off off"],
    ["queued", [], "ok ok active off off off off off off"],
    ["processing", [], "ok ok active off off off off off off"],
    ["extracted", [], "ok ok ok ok ok off hold off off"],
    ["reviewed", [], "ok ok ok ok ok off hold ok off"],
    ["bridged", [voucher()], "ok ok ok ok ok ok hold ok off"],
    ["bridged", [posted], "ok ok ok ok ok ok ok ok ok"],
    ["partially_bridged", [voucher()], "ok ok ok ok ok hold hold ok off"],
    ["partially_bridged", [posted], "ok ok ok ok ok hold hold ok hold"],
    ["failed", [], "ok ok stop off off off off off off"],
    ["rejected_duplicate", [], "ok ok ok stop off off off stop off"],
  ])("%s %j", (status, vouchers, expected) => {
    expect(states(documentDetail({ status, vouchers }))).toBe(expected);
  });

  it("lists the nine stages in order", () => {
    expect(deriveLifecycle(documentDetail()).map((s) => s.title)).toEqual([
      "Upload",
      "Classify",
      "OCR extract",
      "Validate",
      "Match masters",
      "Draft voucher",
      "Approve & post",
      "Review",
      "Reporting",
    ]);
  });

  it("claims nothing past the upload for an unknown status", () => {
    expect(
      states(documentDetail({ status: "on_hold" as DocumentStatus }))
    ).toBe("ok ok off off off off off off off");
  });
});

describe("stops carry their reason", () => {
  it("a failed document shows the error", () => {
    const d = documentDetail({
      status: "failed",
      invoices: [],
      extraction: reading(exception("error", "Could not read this file.")),
    });
    expect(stage(d, "ocr").note).toBe("Could not read this file.");
  });

  it("a duplicate shows the reason and the original file", () => {
    const d = documentDetail({
      status: "rejected_duplicate",
      duplicate: {
        reason: "Invoice 'A-1' was already uploaded.",
        original_document_id: "d0",
        original_filename: "first.pdf",
      },
    });
    expect(stage(d, "validate").note).toBe(
      "Invoice 'A-1' was already uploaded. Original file: first.pdf"
    );
  });
});

describe("validate and masters", () => {
  it("holds on a flagged check until the document is booked", () => {
    const extraction = reading(exception("warning", "Total does not add up."));
    const open = documentDetail({ extraction });
    expect(stage(open, "validate")).toMatchObject({
      state: "hold",
      note: "Total does not add up.",
    });
    const booked = documentDetail({
      status: "bridged",
      vouchers: [posted],
      extraction,
    });
    expect(stage(booked, "validate").state).toBe("ok");
  });

  it("ignores info-level notes", () => {
    const d = documentDetail({
      extraction: reading(exception("info", "Rounded.")),
    });
    expect(stage(d, "validate").state).toBe("ok");
  });

  it("holds on a new party, naming it", () => {
    const d = documentDetail({
      invoices: [documentInvoice({ party_is_new: true })],
    });
    expect(stage(d, "masters").state).toBe("hold");
    expect(stage(d, "masters").note).toContain("Acme Traders");
    // the bridge makes the party ledger with the draft, not at posting
    expect(stage(d, "masters").note).toContain("created when the draft is made");
    expect(stage(d, "masters").note).not.toContain("on posting");
  });

  it("holds when no party name was read", () => {
    const d = documentDetail({
      invoices: [documentInvoice({ party_name: "" })],
    });
    expect(stage(d, "masters").state).toBe("hold");
  });

  it("never books a GSTR-2A", () => {
    expect(states(documentDetail({ kind: "gstr2a" }))).toBe(
      "ok ok ok ok off off off off off"
    );
  });
});

describe("linked vouchers", () => {
  const bridged = (...vouchers: DocumentVoucher[]) =>
    documentDetail({ status: "bridged", vouchers });

  it("holds while any voucher is still a draft", () => {
    const d = bridged(posted, voucher({ id: "v2" }));
    expect(stage(d, "post").state).toBe("hold");
    expect(stage(d, "reporting").state).toBe("hold");
  });

  it("a reversed voucher is not in the books", () => {
    const d = bridged({ ...posted, reversal_voucher_id: "r" });
    expect(stage(d, "post").state).toBe("hold");
    expect(stage(d, "reporting").state).toBe("off");
  });

  it("stops at the draft when every voucher was cancelled", () => {
    const d = bridged(voucher({ status: "cancelled" }));
    expect(stage(d, "draft").state).toBe("stop");
    expect(stage(d, "post").state).toBe("off");
  });

  it("does not claim a draft that the payload doesn't link", () => {
    expect(stage(bridged(), "draft").state).toBe("hold");
  });

  it("documentVersion changes when a voucher is posted or reversed", () => {
    const versions = [
      bridged(voucher()),
      bridged({ ...posted }),
      bridged({ ...posted, reversal_voucher_id: "r" }),
    ].map(documentVersion);
    expect(new Set(versions).size).toBe(3);
  });

  it("documentVersion changes when a stuck job turns stale", () => {
    const doc = { status: "processing", vouchers: [] };
    expect(documentVersion({ ...doc, stale: true })).not.toBe(documentVersion(doc));
  });
});
