import { afterEach, describe, expect, it } from "vitest";

import { S8_CONTRA_ITEMS, S8_ITEMS } from "@/test/fixtures/stock";
import { host, mount, unmount } from "@/test/dom";

import { VoucherItems } from "./voucher-items";

afterEach(() => unmount());

const rows = () =>
  [...host.querySelectorAll('table[aria-label="Items"] tbody tr')].map((r) =>
    [...r.querySelectorAll("td")].map((c) => c.textContent)
  );

describe("Voucher detail Items (FE6)", () => {
  it("renders S8 items as sent, linking to movements", async () => {
    await mount(<VoucherItems items={S8_ITEMS} />);
    expect(rows()).toEqual([
      ["LED Monitor 24in", "20 NOS", "₹9,500.0000", "₹1,90,000.00", "18%"],
    ]);
    expect(host.querySelector("a")!.getAttribute("href")).toBe("/masters/stock/si-monitor");
  });

  it("marks contra lines", async () => {
    await mount(<VoucherItems items={S8_CONTRA_ITEMS} />);
    expect(rows()[0]).toEqual([
      "LED Monitor 24inContra",
      "-20 NOS",
      "₹9,500.0000",
      "-₹1,90,000.00",
      "18%",
    ]);
    expect(host.querySelector("tr[data-contra]")).not.toBeNull();
  });

  it("renders nothing without items; opening lines show no GST", async () => {
    await mount(<VoucherItems items={[]} />);
    expect(host.innerHTML).toBe("");
    await mount(<VoucherItems items={[{ ...S8_ITEMS[0], gst_rate: null }]} />);
    expect(rows()[0][4]).toBe("—");
  });
});
