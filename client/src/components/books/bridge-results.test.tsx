import { afterEach, describe, expect, it, vi } from "vitest";

import type { BridgeItem } from "@/lib/api/types";
import { $, host, mount, unmount } from "@/test/dom";

import { BridgeResults } from "./bridge-results";

vi.mock("next/link", () => ({
  default: ({ href, children }: { href: string; children: React.ReactNode }) => (
    <a href={href}>{children}</a>
  ),
}));
afterEach(() => unmount());

const err = (over: Partial<BridgeItem>): BridgeItem => ({
  invoice_index: 1,
  status: "error",
  voucher_id: null,
  voucher_status: null,
  error_code: "STOCK_UNRESOLVED",
  message: "Line 2: needs a stock item; Line 4: Invoice says KGS; the item is in NOS",
  ...over,
});

describe("bridge stock refusals (plan 0012b)", () => {
  it("STOCK_UNRESOLVED shows the server's line list, the code and what to do", async () => {
    await mount(<BridgeResults items={[err({})]} />);
    expect(host.textContent).toContain("Invoice 2");
    expect(host.textContent).toContain("Not booked");
    expect(host.textContent).toContain("STOCK_UNRESOLVED");
    expect($("[data-bridge-message]")?.textContent).toBe(
      "Line 2: needs a stock item; Line 4: Invoice says KGS; the item is in NOS"
    );
    expect($("[data-bridge-hint]")?.textContent).toMatch(/choose or create an item/);
  });

  it("STOCK_TOTAL_MISMATCH shows the server's amounts", async () => {
    await mount(
      <BridgeResults
        items={[
          err({
            error_code: "STOCK_TOTAL_MISMATCH",
            message: "Stock lines total ₹1,200.00 but the invoice's sales/purchase lines total ₹1,000.00",
          }),
        ]}
      />
    );
    expect(host.textContent).toContain("STOCK_TOTAL_MISMATCH");
    expect($("[data-bridge-message]")?.textContent).toContain("₹1,200.00");
    expect($("[data-bridge-hint]")?.textContent).toMatch(/Check the quantities/);
  });

  it("renders the message as plain text and gives other errors no stock hint", async () => {
    await mount(
      <BridgeResults
        items={[err({ error_code: "NO_FY", message: "<img src=x onerror=alert(1)>" })]}
      />
    );
    expect($("[data-bridge-message] img")).toBeNull();
    expect($("[data-bridge-hint]")).toBeNull();
  });

  it("other invoices still show their drafts", async () => {
    await mount(
      <BridgeResults
        items={[
          { invoice_index: 0, status: "created", voucher_id: "v1", voucher_status: "draft", error_code: null, message: null },
          err({}),
        ]}
      />
    );
    expect(host.textContent).toContain("Draft created");
    expect(host.textContent).toContain("Review draft");
  });
});
