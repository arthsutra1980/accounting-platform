import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { DetailView, type DetailActions } from "./detail-panel";
import type { DocumentRow } from "@/lib/api/auth-types";
import type { DocumentDetail } from "@/lib/api/types";
import { planActions } from "@/lib/inbox-actions";
import { documentDetail, documentInvoice } from "@/test/fixtures/inbox";

const ALL_RIGHTS = { bridge: true, write: true };

const actionsFor = (
  detail: DocumentDetail,
  busy = false,
  rights = ALL_RIGHTS
): DetailActions => ({
  plan: planActions(detail, rights),
  busy,
  onApprove: () => {},
  onDiscard: () => {},
  onRequeue: () => {},
});

const dom = (
  detail: DocumentDetail,
  onEdit?: () => void,
  actions?: DetailActions
) => {
  const el = document.createElement("div");
  el.innerHTML = renderToStaticMarkup(
    <DetailView
      doc={detail as unknown as DocumentRow}
      detail={detail}
      failed={false}
      onRetry={() => {}}
      onEdit={onEdit}
      actions={actions}
    />
  );
  return el;
};

const buttons = (el: HTMLElement) =>
  [...el.querySelectorAll("button")].map((b) => b.textContent);

describe("DetailView", () => {
  it("shows the fields, without confidence, and defers stock", () => {
    const el = dom(
      documentDetail({
        invoices: [documentInvoice({ party_is_new: true })],
      })
    );
    expect([...el.querySelectorAll("dt")].map((d) => d.textContent)).toEqual([
      "Party",
      "GSTIN",
      "Invoice no",
      "Date",
      "Item",
      "HSN / SAC",
      "Qty",
      "Rate",
      "Taxable",
      "CGST",
      "SGST",
      "IGST",
      "Total",
    ]);
    expect(el.textContent).toContain("5-Nov-2026");
    expect(el.textContent).toContain("₹1,180.00");
    expect(el.textContent).toContain(
      "Ledger Acme Traders will be created when the draft is made."
    );
    expect(el.textContent).toContain("stock is deferred");
    expect(el.textContent?.toLowerCase()).not.toContain("confidence");
    expect(el.querySelectorAll("[data-stage]")).toHaveLength(9);
    // no actions when none are wired
    expect(el.querySelector("button")).toBeNull();
  });

  it("offers Approve & post, Edit OCR and Discard on a read invoice", () => {
    const detail = documentDetail();
    const el = dom(detail, () => {}, actionsFor(detail));
    expect(buttons(el)).toEqual(["✓ Approve & post", "✎ Edit OCR", "Discard"]);
  });

  it("offers Fix & re-check first on a rejected duplicate, re-OCR second", () => {
    const detail = documentDetail({ status: "rejected_duplicate" });
    const el = dom(detail, () => {}, actionsFor(detail));
    expect(buttons(el)).toEqual(["Fix & re-check", "Re-run OCR", "Discard"]);
  });

  it("offers Re-queue as the main action on a failed document", () => {
    const detail = documentDetail({ status: "failed", invoices: [] });
    const el = dom(detail, undefined, actionsFor(detail));
    expect(buttons(el)).toEqual(["↻ Re-queue", "Discard"]);
  });

  it.each(["queued", "processing"] as const)(
    "offers Re-queue on a %s document only once it is stuck",
    (status) => {
      const fresh = documentDetail({ status, invoices: [] });
      const freshEl = dom(fresh, undefined, actionsFor(fresh));
      expect(buttons(freshEl)).toEqual(["Discard"]);
      expect(freshEl.querySelector("[data-hint]")).toBeNull();

      const stuck = documentDetail({ status, invoices: [], stale: true });
      const el = dom(stuck, undefined, actionsFor(stuck));
      expect(buttons(el)).toEqual(["↻ Re-queue", "Discard"]);
      expect(el.querySelector('[data-hint="stuck"]')!.textContent).toBe(
        "Stuck for over 30 min"
      );
    }
  );

  it("never offers Approve & post on a GSTR-2A, and says why", () => {
    const detail = documentDetail({ kind: "gstr2a" });
    const el = dom(detail, undefined, actionsFor(detail));
    expect(buttons(el)).toEqual(["Discard"]);
    expect(el.textContent).toContain("never posted");
  });

  it("offers nothing to discard or approve once bridged", () => {
    const detail = documentDetail({ status: "bridged" });
    expect(buttons(dom(detail, undefined, actionsFor(detail)))).toEqual([]);
  });

  it("disables every action while a request is in flight", () => {
    const detail = documentDetail();
    const el = dom(detail, () => {}, actionsFor(detail, true));
    const all = [...el.querySelectorAll("button")];
    expect(all).toHaveLength(3);
    expect(all.every((b) => b.disabled)).toBe(true);
  });

  it("hides actions a role may not take", () => {
    const detail = documentDetail();
    const el = dom(
      detail,
      undefined,
      actionsFor(detail, false, { bridge: false, write: false })
    );
    expect(buttons(el)).toEqual([]);
  });

  it("links each voucher with its number and status", () => {
    const el = dom(
      documentDetail({
        status: "bridged",
        vouchers: [
          {
            id: "v9",
            status: "posted",
            number: "PUR-0009",
            source_item_key: 0,
            voucher_type_id: "t",
            reversal_voucher_id: null,
          },
        ],
      })
    );
    const link = el.querySelector("a")!;
    expect(link.getAttribute("href")).toBe("/books/vouchers/v9");
    expect(link.textContent).toBe("PUR-0009");
    expect(link.parentElement!.textContent).toBe("PUR-0009posted");
    expect(el.textContent).toContain("is already known");
  });

  it("offers no masters note for a stopped document", () => {
    const el = dom(documentDetail({ status: "rejected_duplicate" }));
    expect(el.textContent).not.toContain("stock is deferred");
  });

  describe("party-match note (plan 0011 M11)", () => {
    const matched = (over: {
      name_differs?: boolean;
      gstin_differs?: boolean;
    }) =>
      documentDetail({
        status: "bridged",
        invoices: [
          documentInvoice({
            party_name: "Acme Supplies",
            matched_party: {
              party_id: "p1",
              name: "Acme Supplies Pvt Ltd",
              gstin: "29AAAAA0000A1ZY",
              name_differs: false,
              gstin_differs: false,
              ...over,
            },
          }),
        ],
      });
    const note = (el: HTMLElement) =>
      el.querySelector('[data-note="party-match"]');

    it("says the GSTIN matched a party with another name", () => {
      const el = dom(matched({ name_differs: true }));
      expect(note(el)!.textContent).toContain(
        "Matched by GSTIN to Acme Supplies Pvt Ltd (invoice says Acme Supplies)"
      );
      expect(note(el)!.textContent).not.toContain("GSTIN on this invoice");
    });

    it("says the printed GSTIN differs from the party's", () => {
      const el = dom(matched({ gstin_differs: true }));
      expect(note(el)!.textContent).toContain(
        "GSTIN on this invoice differs from Acme Supplies Pvt Ltd's"
      );
    });

    it("stays hidden when nothing differs or nothing was matched", () => {
      expect(note(dom(matched({})))).toBeNull();
      expect(
        note(dom(documentDetail({ invoices: [documentInvoice()] })))
      ).toBeNull();
    });
  });
});
