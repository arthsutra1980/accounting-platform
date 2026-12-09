import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import * as api from "@/lib/api";
import type { GstLine, Voucher } from "@/lib/api/types";
import { $, button, click, host, mount, submit, type, unmount } from "@/test/dom";

import { PostVoucher } from "./post-voucher";
import {
  gstKind,
  IncompleteGstBadge,
  ReverseChargeBadge,
  VoucherInvoice,
} from "./voucher-invoice";

vi.mock("@/lib/api", async (original) => ({
  ...(await original<typeof import("@/lib/api")>()),
  updateVoucherInvoice: vi.fn(),
  postVoucher: vi.fn(),
}));
let allowed = true;
vi.mock("@/lib/auth/use-can", () => ({ useCan: () => allowed }));
vi.mock("@/lib/auth/auth-context", () => ({
  useAuth: () => ({
    activeCompany: { id: "c1", name: "Co", role: "finance_manager" },
    activeOrg: null,
  }),
}));
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

const LINE: GstLine = {
  line_no: 1,
  hsn_sac: "7208",
  gst_rate: "18",
  taxable_value: "7499.95",
  igst: "0.00",
  cgst: "674.99",
  sgst: "674.99",
  cess: "0.00",
  qty: "10.000",
  uqc: "KGS",
};
const PURCHASE = {
  id: "v1",
  number: null,
  date: "2026-12-01",
  status: "draft",
  reversal_voucher_id: null,
  cancelled_by_voucher_id: null,
  party_invoice_no: "AT/001",
  party_invoice_date: "2026-11-28",
  external_invoice_no: null,
  place_of_supply: "21",
  party_gstin: "21ABCDE1234F1Z5",
  gst_detail_status: "complete",
  gst_lines: [LINE],
  invoice_no: "AT/001",
} as unknown as Voucher;
const SALE = {
  ...PURCHASE,
  party_invoice_no: null,
  party_invoice_date: null,
  external_invoice_no: "EXT-77",
  invoice_no: "EXT-77",
  party_gstin: null,
} as unknown as Voucher;

beforeEach(() => {
  allowed = true;
  vi.mocked(api.updateVoucherInvoice).mockReset().mockResolvedValue(PURCHASE);
  vi.mocked(api.postVoucher).mockReset();
});
afterEach(() => unmount());

describe("gstKind", () => {
  it("only SALES and PURCHASE carry GST detail", () => {
    expect(gstKind("SALES")).toBe("sales");
    expect(gstKind("PURCHASE")).toBe("purchase");
    expect(gstKind("RECEIPT")).toBeNull();
    expect(gstKind(undefined)).toBeNull();
  });
});

describe("VoucherInvoice (plan 0018 A6)", () => {
  it("shows a purchase's invoice no., date, place of supply, GSTIN and the GST lines table", async () => {
    await mount(<VoucherInvoice voucher={PURCHASE} typeCode="PURCHASE" />);
    const text = host.textContent!;
    expect(text).toContain("AT/001");
    expect(text).toContain("28-Nov-2026");
    expect(text).toContain("21ABCDE1234F1Z5");
    const rows = [
      ...host.querySelectorAll('table[aria-label="GST lines"] tbody tr'),
    ].map((r) => [...r.querySelectorAll("td")].map((c) => c.textContent));
    expect(rows).toEqual([
      ["7208", "18%", "₹7,499.95", "₹0.00", "₹674.99", "₹674.99", "₹0.00", "10 KGS"],
    ]);
    expect($("[data-gst-incomplete]")).toBeNull();
  });

  it("a sales voucher shows the external invoice no. and no invoice date", async () => {
    await mount(<VoucherInvoice voucher={SALE} typeCode="SALES" />);
    expect(host.textContent).toContain("External invoice no.");
    expect(host.textContent).toContain("EXT-77");
    expect(host.textContent).not.toContain("Invoice date");
    expect(host.textContent).toContain("Unregistered");
  });

  it("renders nothing for non-GST vouchers", async () => {
    await mount(<VoucherInvoice voucher={PURCHASE} typeCode="RECEIPT" />);
    expect(host.innerHTML).toBe("");
  });

  it("an incomplete voucher carries the badge and notes missing lines", async () => {
    await mount(
      <VoucherInvoice
        voucher={{ ...PURCHASE, gst_detail_status: "incomplete", gst_lines: [], status: "posted" } as Voucher}
        typeCode="PURCHASE"
      />
    );
    expect($("[data-gst-incomplete]")!.textContent).toContain("Incomplete GST details");
    expect(host.textContent).toContain("No GST lines yet.");
    expect(button("Edit invoice details")).toBeUndefined(); // posted: read-only
  });

  it("the badge is silent for complete / null status", async () => {
    await mount(<IncompleteGstBadge status={null} />);
    expect(host.innerHTML).toBe("");
  });

  it("E-C5: a reverse-charge purchase says so; the badge is silent otherwise", async () => {
    await mount(
      <VoucherInvoice voucher={{ ...PURCHASE, reverse_charge: true } as Voucher} typeCode="PURCHASE" />
    );
    expect(host.textContent).toContain("Reverse charge");
    expect(host.textContent).toContain("Yes");
    await mount(<ReverseChargeBadge on />);
    expect($("[data-rcm]")!.textContent).toBe("Reverse charge");
    await mount(<ReverseChargeBadge on={false} />);
    expect(host.innerHTML).toBe("");
  });

  it("a draft's invoice fields are edited through PUT /vouchers/{id}, only what changed", async () => {
    await mount(<VoucherInvoice voucher={PURCHASE} typeCode="PURCHASE" />);
    await click(button("Edit invoice details"));
    await type("invoiceNo", " AT/002 ");
    await submit(host.querySelector("form"));
    expect(vi.mocked(api.updateVoucherInvoice).mock.lastCall).toEqual([
      "v1",
      { party_invoice_no: "AT/002" },
    ]);
    expect(host.querySelector("form")).toBeNull(); // back to read mode
  });

  it("clearing a field sends an empty string; a sales draft edits the external no.", async () => {
    await mount(<VoucherInvoice voucher={SALE} typeCode="SALES" />);
    await click(button("Edit invoice details"));
    await type("invoiceNo", "");
    await submit(host.querySelector("form"));
    expect(vi.mocked(api.updateVoucherInvoice).mock.lastCall).toEqual([
      "v1",
      { external_invoice_no: "" },
    ]);
  });

  it("a server refusal (422) stays in the form, shown as the server's message", async () => {
    const { ApiError } = await import("@/lib/api/errors");
    vi.mocked(api.updateVoucherInvoice).mockRejectedValue(
      new ApiError("bad", 422, "party_invoice_date must not be after the voucher date")
    );
    await mount(<VoucherInvoice voucher={PURCHASE} typeCode="PURCHASE" />);
    await click(button("Edit invoice details"));
    await type("invoiceDate", "2026-11-30");
    await submit(host.querySelector("form"));
    expect(host.querySelector('[role="alert"]')!.textContent).toBe(
      "party_invoice_date must not be after the voucher date"
    );
    expect(host.querySelector("form")).not.toBeNull();
  });

  it("no edit button without vouchers:write", async () => {
    allowed = false;
    await mount(<VoucherInvoice voucher={PURCHASE} typeCode="PURCHASE" />);
    expect(button("Edit invoice details")).toBeUndefined();
  });
});

describe("posting a draft refused for its invoice (A-C3)", () => {
  it("shows the server's 409 message", async () => {
    const { ApiError } = await import("@/lib/api/errors");
    vi.mocked(api.postVoucher).mockRejectedValue(
      new ApiError(
        "conflict",
        409,
        "Enter the supplier's invoice no. and date before posting"
      )
    );
    await mount(<PostVoucher voucher={PURCHASE} />);
    await click(button("Post voucher"));
    await click(button("Confirm post"));
    expect(host.querySelector('[role="alert"]')!.textContent).toContain(
      "Enter the supplier's invoice no. and date before posting"
    );
  });
});
