import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { Voucher } from "@/lib/api/types";
import { $, mount, unmount } from "@/test/dom";

import { VoucherNotes } from "./voucher-notes";

let allowed = true;
vi.mock("@/lib/auth/use-can", () => ({ useCan: () => allowed }));
vi.mock("next/link", () => ({
  default: ({ href, children, ...rest }: { href: string; children: React.ReactNode }) => (
    <a href={href} {...rest}>
      {children}
    </a>
  ),
}));

const BAL = {
  by_rate: [{ gst_rate: "18", taxable: "3000.00", igst: "0.00", cgst: "270.00", sgst: "270.00" }],
  items: [],
};
const SALE = {
  id: "v-s4",
  number: "S0004",
  status: "posted",
  date: "2026-11-10",
  lines: [],
  notes: [
    { id: "v-cn1", number: "CN0001", type: "credit_note", date: "2026-11-20", status: "posted", taxable: "2000.00", tax: "360.00" },
  ],
  note_balance: BAL,
} as unknown as Voucher;

beforeEach(() => {
  allowed = true;
});
afterEach(() => unmount());

describe("VoucherNotes (plan 0018 B4)", () => {
  it("a posted sale lists its notes, the remaining balance and an Issue credit note action", async () => {
    await mount(<VoucherNotes voucher={SALE} typeCode="SALES" />);
    const row = $("[data-note-row]")!;
    expect(row.textContent).toContain("CN0001");
    expect(row.textContent).toContain("Credit note");
    expect(row.textContent).toContain("₹2,000.00");
    expect(row.querySelector("a")!.getAttribute("href")).toBe("/books/vouchers/v-cn1");
    expect($("[data-note-balance]")!.textContent).toContain("Still creditable");
    expect($("[data-note-balance]")!.textContent).toContain("₹3,000.00");
    expect($<HTMLAnchorElement>("[data-issue-note]")!.getAttribute("href")).toBe(
      "/books/new-entry?note=credit_note&against=v-s4"
    );
    expect($("[data-issue-note]")!.textContent).toBe("Issue credit note");
  });

  it("a posted purchase offers Issue debit note", async () => {
    await mount(<VoucherNotes voucher={{ ...SALE, notes: [] }} typeCode="PURCHASE" />);
    expect($("[data-issue-note]")!.textContent).toBe("Issue debit note");
    expect($("[data-issue-note]")!.getAttribute("href")).toContain("note=debit_note");
    expect(host_text()).toContain("None issued");
    expect($("[data-note-balance]")!.textContent).toContain("debitable");
  });

  it("hides the action without write access, when nothing is left, and on non-posted vouchers", async () => {
    allowed = false;
    await mount(<VoucherNotes voucher={SALE} typeCode="SALES" />);
    expect($("[data-issue-note]")).toBeNull();
    allowed = true;
    await mount(
      <VoucherNotes voucher={{ ...SALE, note_balance: { by_rate: [], items: [] } }} typeCode="SALES" />
    );
    expect($("[data-issue-note]")).toBeNull();
    expect(host_text()).toContain("Nothing left");
    await mount(<VoucherNotes voucher={{ ...SALE, status: "draft" }} typeCode="SALES" />);
    expect($("section")).toBeNull();
    await mount(<VoucherNotes voucher={SALE} typeCode="PAYMENT" />);
    expect($("section")).toBeNull();
  });

  it("a note shows 'Against S0004' (linked) and the reason", async () => {
    const cn = {
      id: "v-cn1",
      status: "posted",
      against_voucher_id: "v-s4",
      against_voucher_number: "S0004",
      original_invoice_no: "EXT-9",
      original_invoice_date: "2026-11-10",
      note_reason: "price_change",
      place_of_supply: "21",
      party_gstin: null,
      gst_lines: [],
    } as unknown as Voucher;
    await mount(<VoucherNotes voucher={cn} typeCode="CREDIT_NOTE" />);
    const a = $("[data-against-link]")!;
    expect(a.textContent).toBe("Against S0004");
    expect(a.getAttribute("href")).toBe("/books/vouchers/v-s4");
    expect(host_text()).toContain("Price change");
    expect(host_text()).toContain("EXT-9");
    expect($("[data-issue-note]")).toBeNull();
  });

  it("an unlinked debit note shows the typed original and the supplier's credit note no.", async () => {
    const dn = {
      id: "v-dn1",
      status: "draft",
      against_voucher_id: null,
      original_invoice_no: "SUP/9",
      original_invoice_date: "2026-10-01",
      note_reason: "return",
      party_invoice_no: "SCN-5",
      party_invoice_date: "2026-11-30",
    } as unknown as Voucher;
    await mount(<VoucherNotes voucher={dn} typeCode="DEBIT_NOTE" />);
    expect($("[data-against-link]")).toBeNull();
    expect(host_text()).toContain("SUP/9");
    expect(host_text()).toContain("SCN-5");
    expect(host_text()).toContain("Return");
  });
});

const host_text = () => document.body.textContent ?? "";
