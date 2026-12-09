import { act } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import * as api from "@/lib/api";
import type { Voucher, VoucherType } from "@/lib/api/types";
import { LEDGERS, VOUCHER } from "@/test/fixtures/books";
import { $, flush, host, mount, type, unmount } from "@/test/dom";

import VouchersPage from "./page";

vi.mock("@/lib/api", async (original) => ({
  ...(await original<typeof import("@/lib/api")>()),
  listVouchers: vi.fn(),
  listLedgers: vi.fn(),
  listVoucherTypes: vi.fn(),
}));
vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn() }) }));
vi.mock("@/lib/auth/use-can", () => ({ useCan: () => true }));
vi.mock("@/lib/auth/auth-context", () => ({
  useAuth: () => ({
    activeCompany: { id: "c1", name: "Co", role: "accountant" },
    activeOrg: null,
  }),
}));

const TYPES = [
  { id: "vt-p", name: "Purchase", code: "PURCHASE" },
  { id: "vt-s", name: "Sales", code: "SALES" },
] as VoucherType[];
const PURCHASE: Voucher = {
  ...VOUCHER,
  id: "v-p",
  voucher_type_id: "vt-p",
  number: "P0007",
  invoice_no: "AT/001",
  party_invoice_no: "AT/001",
  gst_detail_status: "complete",
};
const SALE: Voucher = {
  ...VOUCHER,
  id: "v-s",
  voucher_type_id: "vt-s",
  number: "S0001",
  invoice_no: "S0001", // our own number: not repeated in the column
  gst_detail_status: "incomplete",
};
const SALE_EXT: Voucher = { ...SALE, id: "v-e", number: "S0002", invoice_no: "EXT-9" };

const list = () => vi.mocked(api.listVouchers);
const column = (n: number) =>
  [...host.querySelectorAll("tbody tr")].map(
    (r) => r.querySelectorAll("td")[n].textContent
  );
const wait = async (ms: number) => {
  await act(async () => {
    await new Promise((r) => setTimeout(r, ms));
  });
  await flush();
};

beforeEach(() => {
  list().mockReset().mockResolvedValue([PURCHASE, SALE, SALE_EXT]);
  vi.mocked(api.listLedgers).mockReset().mockResolvedValue(LEDGERS);
  vi.mocked(api.listVoucherTypes).mockReset().mockResolvedValue(TYPES);
});
afterEach(() => unmount());

describe("Vouchers list — invoice no. (plan 0018 A7)", () => {
  it("has an Invoice no. column: a purchase's supplier no., a sale's external no., blank for our own", async () => {
    await mount(<VouchersPage />);
    const heads = [...host.querySelectorAll("thead th")].map((h) => h.textContent);
    expect(heads[3]).toBe("Invoice no.");
    expect(column(3)).toEqual(["EXT-9", "—", "AT/001"]);
  });

  it("flags an incomplete-GST voucher in its status cell", async () => {
    await mount(<VouchersPage />);
    expect(host.querySelectorAll("[data-gst-incomplete]")).toHaveLength(2);
  });

  it("searching asks the server with invoice_no= once typing pauses", async () => {
    await mount(<VouchersPage />);
    expect(list()).toHaveBeenLastCalledWith(undefined, "");
    list().mockResolvedValue([PURCHASE]);
    await type($<HTMLInputElement>('[name="search"]')!, " at/001 ");
    expect(list()).toHaveBeenLastCalledWith(undefined, ""); // not yet
    await wait(350);
    expect(list()).toHaveBeenLastCalledWith(undefined, "at/001");
    expect(column(3)).toEqual(["AT/001"]);
  });

  it("an empty search result says which invoice no. matched nothing", async () => {
    await mount(<VouchersPage />);
    list().mockResolvedValue([]);
    await type($<HTMLInputElement>('[name="search"]')!, "ZZ9");
    await wait(350);
    expect(host.textContent).toContain("No vouchers match invoice no. “ZZ9”");
  });
});
