/** Plan 0015 A8: the "company not on this invoice" stop in the inbox detail. */
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { DetailView } from "./detail-panel";
import type { DocumentRow } from "@/lib/api/auth-types";
import type { DocumentDetail, Severity } from "@/lib/api/types";
import { ERRORS_BLOCK_NOTE, planActions } from "@/lib/inbox-actions";
import { documentDetail, documentInvoice, storedInvoice } from "@/test/fixtures/inbox";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT =
  true;

// the per-line stock actions need providers this view doesn't
vi.mock("@/components/inbox/line-stock", () => ({
  InvoiceStockNotes: () => null,
  LineStockCell: () => null,
}));

const flagged = (severity: Severity) =>
  storedInvoice({
    exceptions: [
      {
        code: "COMPANY_NOT_ON_INVOICE",
        severity,
        message: "Your company's GSTIN isn't on this invoice.",
      },
    ],
  });

const guarded = (
  severity: Severity,
  matching?: { id: string; name: string } | null
) =>
  documentDetail({
    extraction: { invoices: [flagged(severity)] },
    invoices: [documentInvoice({ matching_company: matching })],
  });

let root: Root;
let host: HTMLDivElement;
beforeEach(() => {
  host = document.createElement("div");
  document.body.appendChild(host);
  root = createRoot(host);
});
afterEach(() => {
  act(() => root.unmount());
  host.remove();
});

function show(detail: DocumentDetail) {
  act(() => {
    root.render(
      <DetailView
        doc={detail as unknown as DocumentRow}
        detail={detail}
        failed={false}
        onRetry={() => {}}
        actions={{
          plan: planActions(detail, { bridge: true, write: true }),
          busy: false,
          onApprove: () => {},
          onDiscard: () => {},
          onRequeue: () => {},
        }}
      />
    );
  });
}
const approve = () =>
  [...host.querySelectorAll("button")].find((b) =>
    b.textContent?.includes("Approve")
  )!;
const row = () => host.querySelector('[data-exception="COMPANY_NOT_ON_INVOICE"]')!;
const count = () => host.querySelector("[data-exception-count]")!.textContent;

describe("COMPANY_NOT_ON_INVOICE in the inbox", () => {
  it("shows the error and blocks Approve & post", () => {
    show(guarded("error", null));
    expect(row().getAttribute("data-severity")).toBe("error");
    expect(row().textContent).toContain("isn't on this invoice");
    expect(count()).toBe("Needs review · 1 to fix");
    expect(approve().disabled).toBe(true);
    expect(host.textContent).toContain(ERRORS_BLOCK_NOTE);
    // calm, not a crash: neither the note nor the rows are red boxes
    expect(host.querySelector(".bg-danger-bg")).toBeNull();
  });

  it("names the matching company under the error", () => {
    show(guarded("error", { id: "c2", name: "Narsingh" }));
    expect(row().textContent).toContain(
      "It looks like Narsingh's invoice. Discard it here and upload it under Narsingh."
    );
  });

  it("says nothing about another company without one", () => {
    show(guarded("error"));
    expect(host.textContent).not.toContain("looks like");
  });

  it("as a warning leaves Approve & post enabled", () => {
    show(guarded("warning"));
    expect(row().getAttribute("data-severity")).toBe("warning");
    expect(count()).toBe("1 to check");
    expect(approve().disabled).toBe(false);
    expect(host.textContent).not.toContain(ERRORS_BLOCK_NOTE);
  });

  it("keeps a file approvable while one of its invoices is clean", () => {
    const detail = documentDetail({
      extraction: { invoices: [flagged("error"), storedInvoice()] },
      invoices: [documentInvoice(), documentInvoice({ invoice_index: 1 })],
    });
    show(detail);
    expect(approve().disabled).toBe(false);
  });
});
