import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { BridgeResults } from "./bridge-results";
import { BalancedBadge } from "./pills";
import { TrialBalanceTable } from "./trial-balance-table";
import { VoucherJournal } from "./voucher-journal";
import { ledgerMap } from "@/lib/books";
import { LEDGERS, TRIAL_BALANCE, VOUCHER } from "@/test/fixtures/books";

const dom = (node: React.ReactElement) => {
  const el = document.createElement("div");
  el.innerHTML = renderToStaticMarkup(node);
  return el;
};
const cells = (row: Element) =>
  [...row.querySelectorAll("th,td")].map((c) => c.textContent);

describe("TrialBalanceTable", () => {
  it("renders every ledger under its group, with equal totals", () => {
    const el = dom(<TrialBalanceTable report={TRIAL_BALANCE} />);
    for (const line of TRIAL_BALANCE.lines)
      expect(el.textContent).toContain(line.name);
    expect(el.textContent).toContain("Liabilities");
    // plan 0011 FE5: each ledger links to its statement for the same FY
    const first = TRIAL_BALANCE.lines[0];
    expect(
      [...el.querySelectorAll("a")].find((a) => a.textContent === first.name)!
        .getAttribute("href")
    ).toBe(`/masters/ledger?ledger=${first.ledger_id}&fy=${TRIAL_BALANCE.fy_id}`);
    expect(cells(el.querySelector("tfoot tr")!)).toEqual([
      "Total",
      "₹59,000.00",
      "₹59,000.00",
    ]);
  });

  it("badges follow the engine's balanced flag", () => {
    expect(dom(<BalancedBadge balanced />).textContent).toBe("Balanced");
    expect(dom(<BalancedBadge balanced={false} />).textContent).toBe(
      "Not balanced"
    );
  });
});

describe("VoucherJournal", () => {
  it("resolves ledger ids to names with Dr and Cr on their own sides", () => {
    const el = dom(
      <VoucherJournal voucher={VOUCHER} ledgers={ledgerMap(LEDGERS)} />
    );
    const rows = [...el.querySelectorAll("tbody tr")].map(cells);
    expect(rows[0]).toEqual(["Purchase GST 18%", "₹50,000.00", "—"]);
    expect(rows[3]).toEqual(["Acme Supplies Pvt Ltd", "—", "₹59,000.00"]);
  });
});

describe("BridgeResults", () => {
  it("links drafts and shows why an invoice was not booked", () => {
    const el = dom(
      <BridgeResults
        items={[
          {
            invoice_index: 0,
            status: "created",
            voucher_id: "v-9",
            voucher_status: "draft",
            error_code: null,
            message: null,
          },
          {
            invoice_index: 1,
            status: "error",
            voucher_id: null,
            voucher_status: null,
            error_code: "NO_FY",
            message: "no financial year covers 2026-04-08; create it first",
          },
        ]}
      />
    );
    expect(el.querySelector("a")?.getAttribute("href")).toBe(
      "/books/vouchers/v-9"
    );
    expect(el.textContent).toContain("Draft created");
    expect(el.textContent).toContain("NO_FY");
    expect(el.textContent).toContain("create it first");
  });
});
