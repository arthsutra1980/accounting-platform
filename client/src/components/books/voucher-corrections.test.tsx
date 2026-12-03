import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import * as api from "@/lib/api";
import type { Voucher } from "@/lib/api/types";
import { button, click, host, mount, submit, type, unmount } from "@/test/dom";

import { canCorrect, VoucherCorrections } from "./voucher-corrections";

vi.mock("@/lib/api", async (original) => ({
  ...(await original<typeof import("@/lib/api")>()),
  cancelVoucher: vi.fn(),
  reverseVoucher: vi.fn(),
}));
let allowed = true;
vi.mock("@/lib/auth/use-can", () => ({ useCan: () => allowed }));
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));
vi.mock("@/lib/utils", async (original) => ({
  ...(await original<typeof import("@/lib/utils")>()),
  todayIso: () => "2026-12-03",
}));

const POSTED = {
  id: "v1",
  number: "S0001",
  date: "2026-11-10",
  status: "posted",
  reversal_voucher_id: null,
  cancelled_by_voucher_id: null,
} as unknown as Voucher;

beforeEach(() => {
  allowed = true;
  vi.mocked(api.cancelVoucher)
    .mockReset()
    .mockResolvedValue({ ...POSTED, id: "v2", number: "S0002" });
  vi.mocked(api.reverseVoucher)
    .mockReset()
    .mockResolvedValue({ ...POSTED, id: "v3", number: "S0003" });
});
afterEach(() => unmount());

describe("canCorrect (plan 0013 D3)", () => {
  it("only an uncorrected posted non-opening voucher", () => {
    expect(canCorrect(POSTED, "SALES")).toBe(true);
    expect(canCorrect({ ...POSTED, status: "draft" }, "SALES")).toBe(false);
    expect(canCorrect({ ...POSTED, status: "cancelled" }, "SALES")).toBe(false);
    expect(canCorrect({ ...POSTED, reversal_voucher_id: "x" }, "SALES")).toBe(
      false,
    );
    expect(
      canCorrect({ ...POSTED, cancelled_by_voucher_id: "x" }, "SALES"),
    ).toBe(false);
    expect(canCorrect(POSTED, "OPENING_BALANCE")).toBe(false);
    expect(canCorrect(POSTED, undefined)).toBe(false);
  });
});

describe("VoucherCorrections", () => {
  it("is hidden without vouchers:post", async () => {
    allowed = false;
    await mount(<VoucherCorrections voucher={POSTED} typeCode="SALES" />);
    expect(button("Reverse")).toBeUndefined();
    expect(button("Cancel voucher")).toBeUndefined();
  });

  it("cancel needs a reason, then sends it", async () => {
    await mount(<VoucherCorrections voucher={POSTED} typeCode="SALES" />);
    await click(button("Cancel voucher"));
    await submit(host.querySelector("form"));
    expect(host.textContent).toContain("Give a reason");
    expect(api.cancelVoucher).not.toHaveBeenCalled();
    await type("correctionReason", "  wrong customer ");
    await submit(host.querySelector("form"));
    expect(vi.mocked(api.cancelVoucher).mock.lastCall).toEqual([
      "v1",
      { reason: "wrong customer" },
    ]);
  });

  it("reverse sends the date and reason", async () => {
    await mount(<VoucherCorrections voucher={POSTED} typeCode="SALES" />);
    await click(button("Reverse"));
    await type("correctionReason", "returned");
    await submit(host.querySelector("form"));
    expect(vi.mocked(api.reverseVoucher).mock.lastCall).toEqual([
      "v1",
      { reason: "returned", reversal_date: "2026-12-03" },
    ]);
  });

  it("shows a server refusal inline", async () => {
    const { ApiError } = await import("@/lib/api/errors");
    vi.mocked(api.cancelVoucher).mockRejectedValue(
      new ApiError("conflict", 409, "November 2026 (FY 2026-27) is locked."),
    );
    await mount(<VoucherCorrections voucher={POSTED} typeCode="SALES" />);
    await click(button("Cancel voucher"));
    await type("correctionReason", "x");
    await submit(host.querySelector("form"));
    expect(host.querySelector('[role="alert"]')!.textContent).toContain(
      "is locked",
    );
  });
});
