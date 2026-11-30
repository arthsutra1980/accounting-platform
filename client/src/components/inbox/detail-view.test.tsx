import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { DetailView } from "./detail-panel";
import type { DocumentRow } from "@/lib/api/auth-types";
import type { DocumentDetail } from "@/lib/api/types";
import { documentDetail, documentInvoice } from "@/test/fixtures/inbox";

const dom = (detail: DocumentDetail, onEdit?: () => void) => {
  const el = document.createElement("div");
  el.innerHTML = renderToStaticMarkup(
    <DetailView
      doc={detail as unknown as DocumentRow}
      detail={detail}
      failed={false}
      onRetry={() => {}}
      onEdit={onEdit}
    />
  );
  return el;
};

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
      "Ledger Acme Traders will be created on posting."
    );
    expect(el.textContent).toContain("stock is deferred");
    expect(el.textContent?.toLowerCase()).not.toContain("confidence");
    expect(el.querySelectorAll("[data-stage]")).toHaveLength(9);
    // no actions without an editable reading (the FE4 actions come later)
    expect(el.querySelector("button")).toBeNull();
  });

  it("offers Edit OCR as its only action when the reading is editable", () => {
    const el = dom(documentDetail(), () => {});
    expect([...el.querySelectorAll("button")].map((b) => b.textContent)).toEqual(
      ["✎ Edit OCR"]
    );
  });

  it("offers Fix & re-check on a rejected duplicate", () => {
    const el = dom(documentDetail({ status: "rejected_duplicate" }), () => {});
    expect([...el.querySelectorAll("button")].map((b) => b.textContent)).toEqual(
      ["Fix & re-check"]
    );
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
});
